const $ = id => document.getElementById(id);
const money = n => n.toLocaleString('zh-TW');
const two = n => String(n).padStart(2, '0');
const labels = {idle:'尚未開放', open:'現場登記中', locked:'等待開獎', won:'有人猜中', rollover:'無人猜中', void:'本場取消'};
const footer = document.querySelector('footer');
let state, key = '', editing, busy = false, revision = 0;

const cells = Array.from({length:100}, (_, n) => {
    const cell = document.createElement('button');
    cell.onclick = () => edit(n);
    $('grid').append(cell);
    return cell;
});

function render(data) {
    const {status, day, carry, fees, jackpot, pot, winning, total, players, entries = []} = data;
    const open = status === 'open';
    if (day !== state?.day || status !== state?.status) {
        $('notice').textContent = '';
        $('editor').close();
        $('sheet').close();
    }
    state = data;
    $('warning').textContent = data.warning || '';
    $('status').textContent = labels[status];
    $('status').classList.toggle('live', open);
    $('label').textContent = status === 'won' ? '本期中獎金額' : '累積獎金';
    $('amount').textContent = 'NT$ ' + money(status === 'won' ? pot : jackpot);
    $('detail').textContent = status === 'idle' ? '等待下一場例賽' : status === 'void' ? '保留上期獎金' :
        '上期 ' + money(carry) + ' 元 ＋ 本期 ' + money(fees) + ' 元';
    const title = document.createElement('strong');
    let message = '';
    if (winning != null) {
        title.textContent = '開獎號碼 ' + two(winning) + ' · ' + (data.winner || '無人猜中');
        message = day + ' ｜ ' + players + ' 人合計 ' + money(total) + ' 桿。' +
            (data.winner ? (data.paid_out ? '已全額頒獎。' : '待現場頒獎。') + '下期從 0 元開始。' : '全額累積至下期。');
    } else if (status === 'locked') {
        title.textContent = '已截止選號';
        message = day + ' 正式成績發布後，將自動更新開獎結果。';
    } else if (status === 'void') {
        title.textContent = day + ' 例賽取消';
        message = '本期已退款，上期獎金保留。';
    } else if (open && !key) {
        title.textContent = '請向總幹事登記號碼';
        message = day + ' ' + data.cutoff.slice(11,16) + ' 截止，每人 100 元。';
    }
    $('result').hidden = !message;
    $('result').replaceChildren(title, message);
    $('tools').hidden = !key;
    footer.hidden = !key || !entries.length || status === 'void';
    if (!key) return;

    $('start').hidden = !(status === 'idle' || (day < data.today && (data.paid_out || ['rollover','void'].includes(status))));
    $('start').querySelector('label').firstChild.textContent = data.today + ' 截止時間（台北）';
    $('close').hidden = !open;
    $('void').hidden = !['open','locked'].includes(status);
    $('payout').hidden = status !== 'won' || data.paid_out;
    $('board').hidden = !day || status === 'void';
    if ($('board').hidden) return;
    $('heading').textContent = open ? '選號登記' : '本期號碼';
    $('count').textContent = '已登記 ' + entries.length + ' 人';
    $('guide').textContent = open ? day + ' ' + data.cutoff.slice(11,16) + ' 截止。點號碼登記或更正姓名。' : day + ' 已截止，名單已鎖定。';
    const owners = new Map(entries.map(e => [e.number, e.member]));
    cells.forEach((cell,n) => {
        const owner = owners.get(n);
        cell.disabled = !open;
        cell.className = n === winning ? 'winning' : owner ? 'taken' : '';
        cell.textContent = two(n);
        if (owner) {
            const name = document.createElement('small');
            name.textContent = owner;
            cell.append(name);
        }
    });
    if ($('sheet').open) drawSheet();
}

function edit(number) {
    const previous = state.entries.find(e => e.number === number)?.member || null;
    editing = {number, day:state.day, previous};
    $('chosen').textContent = two(number);
    $('intent').textContent = previous ? '更正姓名' : '登記號碼';
    $('member').value = previous || '';
    $('issue').textContent = '';
    showNames();
    $('editor').showModal();
}

function showNames() {
    const {previous, number} = editing;
    const name = $('member').value.trim();
    const used = state.entries.filter(e => e.number !== number).map(e => e.member);
    const available = state.roster.filter(m => !used.includes(m));
    $('names').replaceChildren();
    for (const member of available) {
        if (!available.includes(name) && !member.includes(name)) continue;
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = member;
        button.setAttribute('aria-pressed', String(name === member));
        button.onclick = () => {
            $('member').value = member;
            showNames();
        };
        $('names').append(button);
    }
    $('issue').textContent = used.includes(name) ? '這位會員已登記過號碼' :
        !available.length ? '所有會員皆已登記' : !$('names').childElementCount ? '查無會員，請確認姓名' : '';
    $('save').textContent = previous ? '儲存更正，不重複收款' : '已收 100 元，確認登記 ' + two(number);
    $('save').disabled = busy || !available.includes(name) || previous === name;
}
$('member').oninput = showNames;

function drawSheet() {
    const {day, status, entries, fees, carry, pot} = state;
    $('sheetDay').textContent = day + ' ｜ 共 ' + entries.length + ' 人';
    $('sheetStatus').textContent = status === 'open' ? '登記中・未截止' : '已截止';
    $('pairs').replaceChildren();
    for (const {number, member} of entries) {
        const row = document.createElement('div');
        const id = document.createElement('b');
        id.textContent = two(number);
        row.append(id, member);
        $('pairs').append(row);
    }
    $('subtotal').textContent = '本期 ' + money(fees) + ' 元';
    $('carry').textContent = '上期 ' + money(carry) + ' 元';
    $('prize').textContent = 'NT$ ' + money(pot);
}

function showSheet() {
    drawSheet();
    $('sheet').showModal();
    $('sheet').scrollTop = 0;
}
$('showList').onclick = showSheet;
document.querySelectorAll('.cancel').forEach(b => b.onclick = () => b.closest('dialog').close());

async function refresh() {
    if (busy || document.hidden || !lotteryBase) return;
    const version = ++revision;
    try {
        const next = await lotteryRequest(key ? '/admin' : '', undefined, key);
        if (version === revision) render(next);
    } catch (e) {
        if (version === revision) $('warning').textContent = e.message + '。目前顯示的資料可能已過期。';
    }
}

function logout() {
    ++revision;
    key = '';
    state = editing = null;
    $('tools').hidden = footer.hidden = $('result').hidden = true;
    $('result').replaceChildren();
    $('manage').textContent = '總幹事登入';
    $('member').value = $('notice').textContent = '';
    $('names').replaceChildren();
    $('pairs').replaceChildren();
    cells.forEach(cell => cell.replaceChildren());
    document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
    refresh();
}
$('manage').onclick = () => {
    if (key) logout();
    else {
        $('problem').textContent = '';
        $('desk').showModal();
    }
};
window.addEventListener('pagehide', () => { if (key) logout(); });

async function run(path, body, auth = key) {
    if (busy) return false;
    busy = true;
    ++revision;
    const target = $('editor').open ? $('issue') : $('desk').open ? $('problem') : $('warning');
    target.textContent = '處理中…';
    try {
        const data = await lotteryRequest('/admin' + path, body, auth);
        if (!path) {
            if (!$('desk').open) return false;
            key = auth;
            $('manage').textContent = '登出管理';
            $('desk').close();
        }
        if (key !== auth) return false;
        target.textContent = '';
        render(data);
        return true;
    } catch (e) {
        target.textContent = e.message;
        return false;
    } finally {
        busy = false;
    }
}
$('login').onsubmit = e => {
    e.preventDefault();
    const auth = e.target.elements[0].value.trim();
    e.target.reset();
    run('', undefined, auth);
};
$('start').onsubmit = e => {
    e.preventDefault();
    const cutoff = e.target.elements[0].value;
    if (confirm('開放 ' + state.today + ' 例賽，' + cutoff + ' 截止？當天只能開一次。'))
        run('/start', {day:state.today, cutoff});
};
$('pick').onsubmit = async e => {
    e.preventDefault();
    if (busy || $('save').disabled) return;
    const member = $('member').value.trim();
    const payload = {...editing, member};
    if (payload.previous && !confirm('確認將 ' + two(payload.number) + ' 從 ' + payload.previous + ' 更正為 ' + member + '？')) return;
    if (await run('/assign', payload)) {
        $('editor').close();
        $('notice').textContent = two(payload.number) + '　' + member + (payload.previous ? ' 已更正' : ' 已登記');
    }
};
for (const [action, question] of Object.entries({
    close:'確認截止並鎖定名單？截止後不能再修改。',
    void:'確認全數退回本場入場費並取消？本日無法再開場。',
    payout:'確認已將全部獎金交給中獎人？'
})) {
    $(action).onclick = async () => {
        if (!confirm(state.day + ' ' + question)) return;
        if (await run('/' + action, {day:state.day}) && action === 'close') showSheet();
    };
}

if (lotteryBase) {
    refresh();
    setInterval(refresh, 5000);
    document.addEventListener('visibilitychange', refresh);
    if (location.hash === '#admin') $('desk').showModal();
} else {
    $('manage').hidden = true;
    $('status').textContent = '尚未啟用';
    $('detail').textContent = '等待球隊啟用報到服務';
}
