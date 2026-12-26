// GitHub Pages 部署時填入獨立後端的 HTTPS 網址（不含 /lottery），不可放密鑰。
const LOTTERY_SERVER = '';
const lotteryBase = LOTTERY_SERVER || (['localhost', '127.0.0.1'].includes(location.hostname) ? location.origin : '');

async function lotteryRequest(path = '', body, key) {
    const headers = {};
    if (key) headers.Authorization = 'Bearer ' + key;
    if (body) headers['Content-Type'] = 'application/json';
    const response = await fetch(lotteryBase + '/lottery' + path, {
        method: body ? 'POST' : 'GET', headers, body: JSON.stringify(body),
        cache: 'no-store', signal: AbortSignal.timeout(20000)
    }).catch(() => { throw Error('連線失敗，請稍後再試'); });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.status) {
        throw Error(typeof data.detail === 'string' ? data.detail : '資料異常，請重新確認');
    }
    return data;
}
