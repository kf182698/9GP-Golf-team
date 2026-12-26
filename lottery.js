const $ = id => document.getElementById(id);
const money = n => n.toLocaleString('zh-TW');
const two = n => String(n).padStart(2, '0');
const labels = {idle:'尚未開放', open:'開放選號', locked:'等待開獎', won:'有人猜中', rollover:'無人猜中', void:'本場取消'};
let state, selected = null, mine = null, revision = 0, busy = false;
const footer = document.querySelector('footer');

const cells = Array.from({length:100}, (_, n) => {
    const cell = document.createElement('button');
    cell.textContent = two(n);
    cell.onclick = () => {
        selected = n;
        $('notice').textContent = '';
        renderNumbers();
    };
    $('grid').append(cell);
    return cell;
});

function renderNumbers() {
    const open = state.status === 'open';
    if (state.numbers.includes(selected)) {
        selected = null;
        $('notice').textContent = '號碼剛被選走，請重新選號';
    }
    cells.forEach((cell, n) => {
        const taken = state.numbers.includes(n);
        const active = n === selected || n === mine;
        cell.disabled = !open || taken || busy || mine !== null;
        cell.className = n === state.winning ? 'winning' : active ? 'selected' : taken ? 'taken' : '';
        cell.setAttribute('aria-pressed', String(active));
        cell.setAttribute('aria-label', two(n) + (taken ? ' 已被選' : ''));
    });
    $('confirmPick').disabled = busy || selected === null;
    $('confirmPick').textContent = busy ? '送出中…' : selected === null ? '請先選號' : '確認選擇 ' + two(selected);
}

function render(next) {
    if (state?.day !== next.day) {
        selected = mine = null;
        $('notice').textContent = $('code').value = '';
    }
    state = next;
    const {status, day, numbers, carry, fees, jackpot, pot, winning, total, players} = state;
    const open = status === 'open';
    $('warning').textContent = state.warning || '';
    $('status').textContent = labels[status];
    $('status').classList.toggle('live', open);
    $('label').textContent = status === 'won' ? '本期中獎金額' : '累積獎金';
    $('amount').textContent = 'NT$ ' + money(status === 'won' ? pot : jackpot);
    $('detail').textContent = status === 'idle' ? '等待下一場例賽' : status === 'void' ? '保留上期獎金' :
        '上期 ' + money(carry) + ' 元 ＋ 本期 ' + money(fees) + ' 元';
    $('board').hidden = ['idle','void'].includes(status);
    $('heading').textContent = open ? '選擇號碼' : '本期號碼';
    $('count').textContent = numbers.length + ' / 100 已選';
    footer.hidden = !open;
    $('pick').hidden = mine !== null;
    const result = $('result');
    result.hidden = status === 'idle' || (open && mine === null);
    const title = document.createElement('strong');
    let message = '';
    if (winning != null) {
        title.textContent = '開獎號碼 ' + two(winning) + ' · ' + (state.winner || '無人猜中');
        message = day + ' ｜ ' + players + ' 人合計 ' + money(total) + ' 桿。' +
            (state.winner ? (state.paid_out ? '已全額頒獎。' : '待現場頒獎。') + '下期從 0 元開始。' : '全額累積至下期。');
    } else if (status === 'locked') {
        title.textContent = '已截止選號';
        message = day + ' 正式成績發布後，將自動更新開獎結果。';
    } else if (status === 'void') {
        title.textContent = day + ' 例賽取消';
        message = '本期已退款，上期獎金保留。';
    } else if (mine !== null) {
        title.textContent = '已成功選擇 ' + two(mine);
        message = '請保留報到碼，方便向幹部核對。';
    }
    result.replaceChildren(title, message);
    if (open) {
        $('board').querySelector('p').replaceChildren('猜全場總桿數末兩位，每人限選一號。', document.createElement('br'),
            day.slice(5).replace('-', '/') + ' ' + state.cutoff.slice(11,16) + ' 截止，每人 100 元。');
    } else {
        $('board').querySelector('p').textContent = day + ' 例賽';
    }
    renderNumbers();
}

async function refresh() {
    if (busy || document.hidden || !lotteryBase) return;
    const version = ++revision;
    try {
        const next = await lotteryRequest();
        if (version === revision) render(next);
    } catch (e) {
        if (version === revision) $('warning').textContent = e.message + '。目前顯示的資料可能已過期。';
    }
}

$('pick').onsubmit = async e => {
    e.preventDefault();
    if (busy || selected === null) return;
    const number = selected;
    const code = $('code').value.trim().toUpperCase();
    if (!confirm('確認選擇 ' + two(number) + '？送出後無法更改。')) return;
    busy = true;
    ++revision;
    renderNumbers();
    try {
        const next = await lotteryRequest('/pick', {day:state.day, code, number});
        selected = null;
        mine = number;
        $('code').value = '';
        $('notice').textContent = '選號成功 · 你的號碼是 ' + two(mine);
        render(next);
    } catch (err) {
        $('notice').textContent = err.message;
    } finally {
        busy = false;
        renderNumbers();
        refresh();
    }
};

let admin, key, pending = false;
const desk = $('desk');
$('manage').onclick = () => desk.showModal();
$('exit').onclick = () => desk.close();
desk.onclose = () => {
    admin = key = null;
    $('login').reset();
    $('login').hidden = false;
    $('tools').hidden = true;
    $('cash').replaceChildren();
    $('problem').textContent = $('report').textContent = '';
};

function showDesk(data) {
    admin = data;
    const {day, today, status, entries = [], roster = [], paid_out} = data;
    $('login').hidden = true;
    $('tools').hidden = false;
    $('session').textContent = (day || today) + ' · ' + labels[status] + (status === 'open' ? ' 至 ' + data.cutoff.slice(11,16) : '');
    $('start').querySelector('label').firstChild.textContent = today + ' 截止時間（台北）';
    $('start').hidden = !(status === 'idle' || (day < today && (paid_out || ['rollover','void'].includes(status))));
    $('close').hidden = status !== 'open';
    $('void').hidden = !['open','locked'].includes(status);
    $('payout').hidden = status !== 'won' || paid_out;
    const waiting = entries.filter(e => e.number === null).length;
    $('report').textContent = day ? '收款 ' + entries.length + ' 人，共 ' + money(data.fees) + ' 元，未選號 ' + waiting + ' 人。' +
        (data.winner ? data.winner + ' 中獎 ' + money(data.pot) + ' 元' + (paid_out ? '（已頒獎）' : '（待頒獎）') : '') : '';
    $('cash').replaceChildren();
    for (const member of roster) {
        const entry = entries.find(e => e.member === member);
        if (!entry && status !== 'open') continue;
        const row = document.createElement('div');
        row.className = 'row';
        row.textContent = member;
        if (entry) {
            const code = document.createElement('code');
            code.textContent = entry.number !== null ? '已選 ' + two(entry.number) :
                status === 'open' ? entry.code : '未選號';
            row.append(code);
        } else {
            const button = document.createElement('button');
            button.textContent = '收款 100 元';
            button.onclick = () => {
                if (confirm('已收到 ' + member + ' 的 100 元？')) run('/checkin', {day, member});
            };
            row.append(button);
        }
        $('cash').append(row);
    }
}

async function run(path = '', body) {
    if (pending) return;
    pending = true;
    $('problem').textContent = '處理中…';
    try {
        const data = await lotteryRequest('/admin' + path, body, key);
        if (desk.open && key) {
            showDesk(data);
            $('problem').textContent = '';
        }
        refresh();
    } catch (e) {
        $('problem').textContent = e.message;
    } finally {
        pending = false;
    }
}
$('login').onsubmit = e => {
    e.preventDefault();
    key = e.target.elements[0].value.trim();
    e.target.reset();
    run();
};
$('refresh').onclick = () => run();
$('start').onsubmit = e => {
    e.preventDefault();
    const cutoff = e.target.elements[0].value;
    if (confirm('開放 ' + admin.today + ' 例賽，' + cutoff + ' 截止？當天只能開一次。'))
        run('/start', {day:admin.today, cutoff});
};
for (const [action, question] of Object.entries({
    close:'確認提早截止？未選號者將無法再選。',
    void:'確認全數退回本場入場費並取消？本日無法再開場。',
    payout:'確認已將全部獎金交給中獎人？'
})) {
    $(action).onclick = () => {
        if (confirm(admin.day + ' ' + question)) run('/' + action, {day:admin.day});
    };
}
if (lotteryBase) {
    refresh();
    setInterval(refresh, 5000);
    document.addEventListener('visibilitychange', refresh);
    if (location.hash === '#admin') desk.showModal();
} else {
    $('manage').hidden = true;
    $('status').textContent = '尚未啟用';
    $('detail').textContent = '等待球隊啟用報到服務';
}
