'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// every change carries this header; another website can't set it (CSRF protection on the server)
const api = (p, o={}) => fetch('api/' + p, {headers:{'Content-Type':'application/json', 'X-Contest-Assistant':'1'}, ...o}).then(r => r.json());
let tab = 'new';
let MIN_SCORE = 60;
// "Open giveaway" links carry a signed marker for the auto-fill script. The add-on only signs giveaways
// that passed the legit check and use HTTPS; links that aren't http(s) are never rendered as links.
function safeUrl(u){ return /^https?:\/\//i.test(u || '') ? u : '#'; }
function openHref(g){
  const url = safeUrl(g.url_final || g.url);
  if(!g.open_sig || url === '#') return url;
  return url + (url.includes('#') ? '&' : '#') + `ca=${g.id}~${g.open_host}~${g.open_sig}`;
}

const today = () => new Date().toISOString().slice(0,10);
const DF = new Intl.DateTimeFormat('en-GB', {day:'numeric', month:'short', year:'numeric'});
const fmtDate = iso => iso ? DF.format(new Date(iso + 'T12:00:00')) : '';
const fmtDay = ts => DF.format(new Date(ts*1000));
const fmtTs = ts => ts ? new Date(ts*1000).toLocaleString('en-GB',{dateStyle:'medium',timeStyle:'short'}) : 'never';
const daysLeft = iso => { const d = Math.ceil((new Date(iso) - new Date(today()))/864e5); return d<=0 ? 'Ends today' : d===1 ? 'Ends tomorrow' : `Ends in ${d} days`; };
const plural = (n, one, many) => `${n} ${n===1 ? one : many}`;

function toast(msg){ const t=$('#toast'); t.textContent=msg; t.style.display='block'; clearTimeout(toast.h); toast.h=setTimeout(()=>t.style.display='none',4500); }

async function stats(){
  const s = await api('status'); const c = s.counts;
  MIN_SCORE = s.min_score ?? 60;
  const neu = c.new||0, ent = c.entered||0, win = c.won||0;
  const due = c.daily_due||0;
  const stat = (v, l, cls, id) => `<div class="stat" data-stat="${id}"><span class="v ${v ? cls : ''}">${v}</span><span class="l">${l}</span></div>`;
  $('#summary').innerHTML = stat(neu,'New','','new') + stat(due,'Today','hot','today') + stat(ent,'Entered','','entered') + stat(win,'Won','win','won');
  $('#sub').textContent = due ? `${plural(due,'daily giveaway','daily giveaways')} to enter again today`
    : neu ? `${plural(neu,'new giveaway','new giveaways')} waiting for you` : 'Nothing new right now';
  document.querySelectorAll('[data-c]').forEach(el => { const v = c[el.dataset.c]||0; el.textContent = v || ''; });
  return s;
}

function isEnded(g){ return g.active === 'ended' || (g.ends && g.ends < today()); }

function chips(g){
  const out = [];
  // Onyx: only one coloured value per card – a due daily entry wins over the end date
  const dueToday = g.daily && g.status === 'entered' && !isEnded(g) &&
    !(g.last_entry_at && new Date(g.last_entry_at*1000).toDateString() === new Date().toDateString());
  if(isEnded(g)) out.push('<li class="chip">Ended</li>');
  else if(g.active === 'running') out.push(`<li class="chip ${dueToday || g.status === 'won' ? '' : 'go'}" ${g.ends ? `title="Ends ${fmtDate(g.ends)}"` : ''}>${g.ends ? daysLeft(g.ends) + ', ' + fmtDate(g.ends) : 'Running'}</li>`);
  else out.push('<li class="chip">End date unknown</li>');

  out.push(g.entered_at
    ? `<li class="chip">✓ Entered ${fmtDay(g.entered_at)}${g.entries > 1 ? `, ${g.entries} times` : ''}</li>`
    : '<li class="chip">Not entered yet</li>');
  if(g.daily){
    const today_ = g.last_entry_at && new Date(g.last_entry_at*1000).toDateString() === new Date().toDateString();
    out.push(g.status === 'entered' && !isEnded(g)
      ? (today_ ? '<li class="chip">✓ Done for today</li>' : '<li class="chip go">Daily: enter again today</li>')
      : '<li class="chip">Daily giveaway</li>');
  }
  if(g.status === 'ignored') out.push('<li class="chip">You ignored this</li>');

  if(g.entered_at || g.status === 'won'){
    const res = {
      'win reported':'<li class="chip win">Win reported by mail</li>',
      'not won':'<li class="chip lost">Not won</li>',
      'no message':'<li class="chip">No win mail, probably not won</li>'
    }[g.result];
    out.push(res || (g.status === 'won' ? '<li class="chip win">Won</li>'
      : isEnded(g) ? '<li class="chip">Waiting for the draw</li>' : '<li class="chip">Result open</li>'));
  }
  return `<ul class="chips">${out.join('')}</ul>`;
}

function checks(g){
  const good = (g.good||[]).map(t => `<span>${esc(t)}</span>`);
  const bad = (g.flags||[]).map(t => `<span class="bad">${esc(t)}</span>`);
  if(!good.length && !bad.length) return '';
  return `<div class="checks">${good.length ? 'Found: ' + good.join('') : ''}${good.length && bad.length ? '. ' : ''}${bad.length ? 'Watch out: ' + bad.join('') : ''}</div>`;
}

function ticket(g, compact=false){
  const url = esc(openHref(g));
  const open = `<a class="b main" href="${url}" target="_blank" rel="noopener noreferrer" data-testid="open" data-open="${g.id}" data-title="${esc(g.title)}">Open giveaway</a>`;
  let actions = {
    new: `${open}<button class="b" data-act="enter" data-id="${g.id}">Entered</button>
          <button class="b quiet" data-act="ignore" data-id="${g.id}">Ignore</button>`,
    entered: `${g.daily && !isEnded(g) ? `${open}<button class="b" data-act="today" data-id="${g.id}">Done for today</button>` : ''}
          <button class="b" data-act="won" data-id="${g.id}">Won</button>
          <button class="b" data-act="lost" data-id="${g.id}">Not won</button>
          <button class="b quiet" data-act="unenter" data-id="${g.id}">Not entered after all</button>
          <button class="b quiet" data-act="${g.daily ? 'notdaily' : 'daily'}" data-id="${g.id}">${g.daily ? 'Not a daily giveaway' : 'Mark as daily'}</button>`,
    won: `<button class="b quiet" data-act="unwon" data-id="${g.id}">Not won after all</button>`,
    filtered: `${open}<button class="b" data-act="restore" data-id="${g.id}">Show anyway</button>`,
    ignored: `${open}<button class="b" data-act="restore" data-id="${g.id}">Show again</button>`,
    expired: ''
  }[g.status] || '';
  if(compact) actions = `${open}<button class="b" data-act="today" data-id="${g.id}">Done for today</button>`;
  const cls = g.status === 'won' || g.status === 'entered' ? 'in' : isEnded(g) || g.status === 'expired' ? 'off' : '';
  const stamp = g.status === 'won' ? '<div class="stamp won">Won</div>' : g.status === 'entered' ? '<div class="stamp">Entered</div>' : '';
  return `<article class="ticket ${cls}" id="g${g.id}" data-testid="ticket">
    <div class="t-body">
      <div class="serial">Ticket No. ${String(g.id).padStart(6,'0')}</div>
      <h3 class="t-title">${esc(g.title)}</h3>
      <div class="domain">${esc(g.domain)}</div>
      ${chips(g)}${checks(g)}
      ${actions ? `<div class="actions">${actions}</div>` : ''}
    </div>
    <div class="t-stub" title="Legitimacy score from 0 to 100">
      <span class="score ${g.score < 60 ? 'lo' : ''}">${g.score}</span><span class="score-l">Legit score</span>
    </div>
    ${stamp}
  </article>`;
}

const EMPTY = {
  new:['No new tickets right now','Add giveaway feeds under Setup, or paste a link above.'],
  ignored:['',''],
  entered:['No entries yet','Open a new giveaway, enter it, then tap Entered.'],
  won:['Nothing won yet','As soon as a win mail arrives, the ticket shows up here.'],
  expired:['Nothing expired',''], filtered:['Nothing filtered out','Dodgy giveaways and ones you ignored land here.']
};

async function detailsPanel(){
  const p = await api('profile');
  if(!p.length) return '';
  return `<details class="panel" id="mydetails"><summary><h2>My details</h2></summary>
    <p>For the Home Assistant app, where the bookmark doesn’t work: tap a field to copy it, then paste it into the form.</p>
    <ul class="copylist">${p.map(f => `<li><button data-copy="${esc(f.value)}"><small>${esc(f.label)}</small>${esc(f.value)}</button></li>`).join('')}</ul>
  </details>`;
}

async function showGiveaways(status){
  const [rows, daily, details] = await Promise.all([
    api('giveaways?status=' + status),
    status === 'new' ? api('daily') : Promise.resolve([]),
    status === 'new' ? detailsPanel() : Promise.resolve('')]);
  let top = '';
  if(daily.length) top += `<h2 class="section-h">Enter again today</h2>
      <p class="section-p">These giveaways take one entry per day. Enter, then tap Done for today.</p>
      ${daily.map(g => ticket(g, true)).join('')}<h2 class="section-h">New giveaways</h2>`;
  if(status === 'new') top += details + `<div class="panel">
      <h2>Check a link yourself</h2>
      <form class="row" id="addform"><input type="url" id="addurl" required placeholder="https://… giveaway page" aria-label="Giveaway link">
      <button class="pb main" type="submit">Check</button></form>
      <p>How it works: open a giveaway. With the auto-fill script (see Setup) the form is already filled and the entry is recorded when you submit. You solve the captcha and tick the boxes yourself.</p></div>`;
  if(status === 'entered') top = `<div class="row top">
      <button class="pb" data-run="recheck">Check end dates</button><button class="pb" data-run="mail">Check inbox</button></div>`;
  const [h, p] = EMPTY[status];
  $('#main').innerHTML = top + (rows.length ? rows.map(g => ticket(g)).join('') : `<div class="empty"><strong>${h}</strong>${p}</div>`);
  const f = $('#addform'); if(f) f.onsubmit = addUrl;
}

async function addUrl(e){
  e.preventDefault();
  const inp = $('#addurl'), url = inp.value.trim(); if(!url) return;
  inp.disabled = true; toast('Checking the page …');
  const r = await api('giveaways', {method:'POST', body:JSON.stringify({url})});
  inp.disabled = false;
  if(r.error) toast(r.error); else toast(r.status === 'new' ? 'Added' : `Added as ${r.status}`);
  showGiveaways('new'); stats();
}

async function act(btn){
  const id = btn.dataset.id, a = btn.dataset.act, card = $('#g'+id);
  if(a === 'today'){
    await api(`giveaways/${id}/entered-today`, {method:'POST'});
    toast('Done for today'); render(); return stats();
  }
  if(a === 'daily' || a === 'notdaily'){
    await api(`giveaways/${id}/daily`, {method:'POST', body:JSON.stringify({daily: a === 'daily'})});
    toast(a === 'daily' ? 'Marked as daily giveaway' : 'No longer a daily giveaway'); return render();
  }
  if(a === 'lost'){
    await api(`giveaways/${id}/result`, {method:'POST', body:JSON.stringify({result:'not won'})});
    toast('Marked as not won'); return render();
  }
  const status = {enter:'entered', ignore:'ignored', won:'won', unenter:'new', unwon:'entered', restore:'new'}[a];
  await api(`giveaways/${id}/status`, {method:'POST', body:JSON.stringify({status})});
  if(a === 'enter' || a === 'won'){
    card.classList.add('in');
    card.querySelector('.stamp')?.remove();
    card.insertAdjacentHTML('beforeend', `<div class="stamp thunk ${a==='won'?'won':''}">${a==='won'?'Won':'Entered'}</div>`);
    toast(a === 'won' ? 'Marked as won' : 'Marked as entered');
  } else {
    toast({ignore:'Ignored', unenter:'Moved back to New', unwon:'Moved back to Entered', restore:'Moved back to New'}[a]);
  }
  card.classList.add('leaving');
  setTimeout(() => { card.remove(); if(!document.querySelector('.ticket')) render(); }, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 900);
  stats();
}

async function showMails(){
  const rows = await api('mails');
  const label = {win:'Possible win', suspicious:'Careful, probably a scam', confirmation:'Confirm your entry', lost:'Not won', entry:'Entry confirmed'};
  $('#main').innerHTML = `<div class="row top"><button class="pb" data-run="mail">Check inbox now</button></div>` +
    (rows.length ? rows.map(m => `<article class="mail ${m.kind}" data-testid="mail">
      <div class="m-kind">${label[m.kind]||m.kind}</div>
      <div class="m-subj">${esc(m.subject)}</div>
      <div class="m-meta">From ${esc(m.sender)}</div>
      <div class="m-meta">${m.giveaway_title ? 'Belongs to: <b>' + esc(m.giveaway_title) + '</b>' : 'Not matched to any of your giveaways'}</div>
      ${(m.flags||[]).length ? `<div class="m-warn">Warning signs: ${m.flags.map(esc).join(', ')}</div>` : ''}
      ${m.kind==='suspicious' ? '<div class="m-warn">Don’t pay anything and don’t share bank details. Real prizes never cost money.</div>' : ''}
      <div class="m-snip">${esc(m.snippet)}</div></article>`).join('')
    : '<div class="empty"><strong>No contest mails</strong>Wins, confirmations and rejections show up here automatically.</div>');
}

async function showSetup(){
  const [s, bm] = await Promise.all([api('status'), api('bookmarklet')]);
  const href = 'javascript:' + encodeURIComponent(bm.code);
  const st = k => { const x = s.state[k]; return `${fmtTs(x.last)}${x.error ? ` <span class="err">Error: ${esc(x.error)}</span>` : ''}`; };
  $('#main').innerHTML = `
  ${s.profile_missing.length ? `<div class="panel alert"><h2>Your details are missing</h2><p>Add these in the add-on’s Configuration tab: <b>${s.profile_missing.join(', ')}</b>. Then restart the add-on.</p></div>` : ''}
  <div class="panel" id="feeds"><h2>Giveaway sources</h2>
    <p>The add-on checks these RSS feeds every few hours. The easiest source is a Google Alert:
      create one at <a href="https://www.google.com/alerts?q=%22Gewinnspiel%22+%22Teilnahmeschluss%22" target="_blank" rel="noopener noreferrer">google.com/alerts</a>,
      set “Deliver to” to <b>RSS feed</b>, then paste the feed link here.</p>
    <form class="row" id="feedform"><input type="url" id="feedurl" required placeholder="https://… feed link" aria-label="Feed link">
      <button class="pb main" type="submit">Add feed</button></form>
    <p id="feedmsg" role="status"></p>
    <ul class="flist" id="feedlist"></ul></div>
  <div class="panel"><h2>Inbox</h2>
    <p>${s.imap ? 'Your contest inbox is set up. The spam folder is found and checked automatically.' : '<span class="err">Not set up yet.</span> Add imap_server, imap_user and imap_password in the Configuration tab. Gmail needs an app password.'}</p>
    <div class="row"><button class="pb" id="imaptest">Test connection</button></div>
    <p id="imapmsg" role="status"></p></div>
  <div class="panel" id="script"><h2>Auto-fill script (recommended)</h2>
    <p>Fills the form as soon as you open a giveaway from here, and marks it as entered when you submit. You only solve the captcha, tick the boxes and tap submit.</p>
    <p>It only fills giveaways that passed the legit check, only on their own website and only over HTTPS. Hidden fields stay empty, and the page can’t read your details.</p>
    <ol class="steps">
      <li>On your phone, install <b>Firefox</b> and the <b>Tampermonkey</b> add-on (Firefox menu → Add-ons). On a computer, Tampermonkey works in any browser.</li>
      <li>Open Home Assistant in that browser, come back here and tap <b>Install script</b>. Tampermonkey asks you to confirm.</li>
      <li>Open giveaways from this list in that browser. Reports reach the add-on in your home network; away from home they’re sent later.</li>
    </ol>
    <div class="field"><label for="hahost">Home Assistant address in your home network</label>
      <input id="hahost" autocomplete="off" spellcheck="false" placeholder="e.g. 192.168.1.20 or homeassistant.local">
      <input id="haport" class="port" inputmode="numeric" aria-label="Report port"></div>
    <div class="row"><a class="pb main" id="instscript" href="#" target="_blank" rel="noopener noreferrer">Install script</a><button class="pb" id="cpyscript">Copy script</button></div>
    <p id="scriptmsg">${s.last_report_at ? 'Last entry reported: ' + fmtTs(s.last_report_at) : 'No entries reported yet.'}</p>
    <div class="row"><button class="b quiet" id="resetkey">Reset secret key</button></div></div>
  <div class="panel"><h2>Set up the Fill in bookmark</h2>
    <p>The bookmark types your name, address and email into the giveaway form. It <b>never</b> submits anything. You solve the captcha, accept the terms and submit yourself.</p>
    <a class="bm" href="${href}" id="bm" data-testid="bookmarklet">Fill in</a>
    <ol class="steps">
      <li><b>On a computer:</b> drag the Fill in button to your bookmarks bar.</li>
      <li><b>On a phone (Chrome):</b> copy the code, bookmark any page, rename it to “Fill in” and paste the code as its URL.</li>
      <li>On the giveaway page, type “Fill in” into the address bar and pick the bookmark.</li>
    </ol>
    <div class="row"><button class="pb" id="cpy">Copy code</button></div>
    <p>If you change your details: restart the add-on and create the bookmark again.</p></div>
  <div class="panel"><h2>Automatic checks</h2>
    <p>Giveaway search, last run: ${st('search')}</p>
    <p>End dates, last run: ${st('recheck')}</p>
    <p>Inbox (${s.imap ? 'set up' : '<span class="err">not set up yet</span>'}), last run: ${st('mail')}</p>
    <div class="row"><button class="pb" data-run="search">Search now</button><button class="pb" data-run="recheck">Check end dates</button><button class="pb" data-run="mail">Check inbox</button></div></div>
  <div class="panel"><h2>Blocked words</h2>
    <p>Giveaways with one of these words in the title are filtered out. Separate them with commas.</p>
    <textarea id="blocked" aria-label="Blocked words" placeholder="e.g. Kreuzfahrt, Lotto, Casino"></textarea>
    <div class="row"><button class="pb" id="saveblocked">Save blocked words</button></div></div>
  <div class="panel"><h2>Stay safe</h2>
    <p>Use a separate email address just for giveaways. Its spam folder is checked too, because win mails often land there.</p>
    <p>Real prizes never cost money. Anyone asking for fees, shipping costs or bank details is running a scam.</p>
    <p>Leave partner marketing boxes unticked, otherwise your address gets passed on. Only give your phone number when it’s required.</p></div>`;
  loadFeeds();
  const h = $('#hahost'), pt = $('#haport');
  let saved = {}; try { saved = JSON.parse(localStorage.getItem('ca-script') || '{}'); } catch {}
  h.value = saved.host || (/^(\d+\.){3}\d+$|\.local$/.test(location.hostname) ? location.hostname : '');
  pt.value = saved.port || s.report_port;
  const scriptUrl = () => `api/userscript.user.js?host=${encodeURIComponent(h.value.trim())}&port=${encodeURIComponent(pt.value.trim())}`;
  const sync = () => { $('#instscript').href = scriptUrl(); try { localStorage.setItem('ca-script', JSON.stringify({host:h.value.trim(), port:pt.value.trim()})); } catch {} };
  h.oninput = pt.oninput = sync; sync();
  $('#instscript').onclick = e => { if(!h.value.trim()){ e.preventDefault(); toast('Enter your Home Assistant address first'); } };
  $('#cpyscript').onclick = async () => {
    if(!h.value.trim()) return toast('Enter your Home Assistant address first');
    const r = await fetch(scriptUrl());
    const txt = await r.text();
    if(!r.ok){ try { toast(JSON.parse(txt).error); } catch { toast('Couldn’t build the script'); } return; }
    try { await navigator.clipboard.writeText(txt); toast('Script copied. In Tampermonkey: Create a new script, paste, save.'); }
    catch { toast('Copy failed, use Install script instead'); }
  };
  $('#resetkey').onclick = async () => {
    await api('userscript/reset-key', {method:'POST'});
    toast('New key created. Install the script again on every device.');
  };
  const bw = await api('blocked-words');
  $('#blocked').value = bw.from_ui.join(', ');
  if(bw.from_config.length) $('#blocked').placeholder = 'Also from Configuration: ' + bw.from_config.join(', ');
  $('#saveblocked').onclick = async () => {
    await api('blocked-words', {method:'POST', body:JSON.stringify({words: $('#blocked').value.split(',')})});
    toast('Blocked words saved');
  };
  $('#feedform').onsubmit = async e => {
    e.preventDefault();
    const url = $('#feedurl').value.trim(); $('#feedmsg').textContent = 'Checking the feed …'; $('#feedmsg').className = '';
    const r = await api('feeds', {method:'POST', body:JSON.stringify({url})});
    $('#feedmsg').textContent = r.ok ? `Added. ${r.message}` : r.message;
    $('#feedmsg').className = r.ok ? 'ok' : 'err';
    if(r.ok){ $('#feedurl').value = ''; loadFeeds(); }
  };
  $('#imaptest').onclick = async () => {
    const m = $('#imapmsg'); m.className = ''; m.textContent = 'Connecting …';
    const r = await api('imap/test');
    if(r.ok){ m.className = 'ok'; m.textContent = `Connected. Checking: ${r.checked.join(', ')}.` + (r.spam.length ? '' : ' No spam folder found, add it under imap_folders.'); }
    else { m.className = 'err'; m.textContent = r.error; }
  };
  $('#bm').onclick = e => { e.preventDefault(); toast('Don’t tap it here. Drag the button to your bookmarks bar.'); };
  $('#cpy').onclick = async () => { try { await navigator.clipboard.writeText(href); toast('Code copied'); } catch { prompt('Copy the code:', href); } };
}

async function loadFeeds(){
  const f = await api('feeds');
  const rows = f.from_config.map(u => `<li><span>${esc(u)}</span><span class="src">from Configuration</span></li>`)
    .concat(f.from_ui.map(u => `<li><span>${esc(u)}</span><button class="linkbtn" data-delfeed="${esc(u)}">Remove</button></li>`));
  $('#feedlist').innerHTML = rows.join('') || '<li><span>No feeds yet. Without feeds, only links you paste yourself are checked.</span></li>';
}

// --- "Did you enter?" when you come back from a giveaway ------------------------
function remember(id, title){ try { sessionStorage.setItem('ca-pending', JSON.stringify({id, title, at: Date.now()})); } catch {} }
async function askIfEntered(){
  if(document.visibilityState !== 'visible') return;
  let p; try { p = JSON.parse(sessionStorage.getItem('ca-pending') || 'null'); } catch {}
  if(!p || Date.now() - p.at < 8000) return;
  sessionStorage.removeItem('ca-pending');
  const g = await api('giveaways/' + p.id);
  if(!g || g.status !== 'new') { render(); stats(); return; }   // script or mail already marked it
  $('#askq').textContent = `Did you enter “${g.title}”?`;
  $('#ask').style.display = 'block';
  $('#askyes').onclick = async () => {
    $('#ask').style.display = 'none';
    await api(`giveaways/${g.id}/status`, {method:'POST', body:JSON.stringify({status:'entered'})});
    toast('Marked as entered'); render(); stats();
  };
  $('#askno').onclick = () => { $('#ask').style.display = 'none'; };
}
document.addEventListener('visibilitychange', askIfEntered);
window.addEventListener('focus', askIfEntered);

async function runNow(job){
  await api('run/' + job, {method:'POST'});
  toast({search:'Searching, this takes a few minutes', recheck:'Checking end dates', mail:'Checking your inbox'}[job]);
  setTimeout(() => { render(); stats(); }, job === 'mail' ? 6000 : 15000);
}

function render(){
  if(tab === 'mails') return showMails();
  if(tab === 'setup') return showSetup();
  return showGiveaways(tab);
}

$('#nav').onclick = e => {
  const b = e.target.closest('button'); if(!b) return;
  document.querySelectorAll('#nav button').forEach(x => x.setAttribute('aria-selected', x === b));
  tab = b.dataset.t; render();
};
$('#main').addEventListener('click', async e => {
  const o = e.target.closest('[data-open]');
  if(o){ remember(+o.dataset.open, o.dataset.title); return; }
  const c = e.target.closest('[data-copy]');
  if(c){ try { await navigator.clipboard.writeText(c.dataset.copy); c.classList.add('done'); toast('Copied: ' + c.dataset.copy); } catch { prompt('Copy:', c.dataset.copy); } return; }
  const d = e.target.closest('[data-delfeed]');
  if(d){ await api('feeds', {method:'DELETE', body:JSON.stringify({url:d.dataset.delfeed})}); toast('Feed removed'); return loadFeeds(); }
  const a = e.target.closest('[data-act]'); if(a) return act(a);
  const r = e.target.closest('[data-run]'); if(r) return runNow(r.dataset.run);
});
stats(); render();
