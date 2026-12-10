// EndIt chat panel. Talks to server.py (/api/models, /api/chat). Local Ollama models by default; Claude optional.
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  const store = { get: k => { try { return localStorage.getItem('endit.' + k); } catch (e) { return null; } },
                  set: (k, v) => { try { v == null ? localStorage.removeItem('endit.' + k) : localStorage.setItem('endit.' + k, v); } catch (e) {} } };
  const HA = (() => { try { return localStorage.getItem('bb.lang') === 'ha'; } catch (e) { return false; } })();
  const L = (en, ha) => HA ? ha : en;   // Hausa wording: please have a native speaker review
  const host = document.getElementById('mapwrap') || document.body;
  host.insertAdjacentHTML('beforeend', `
    <button id="enditBtn" title="Ask EndIt about attacks, risk and safety">💬 ${L('Ask EndIt', 'Tambayi EndIt')}</button>
    <div id="endit" role="dialog" aria-label="EndIt assistant">
      <header><b>End<span>It</span></b><span class="grow"></span>
        <button id="enditNew" title="New conversation">🗑</button><button id="enditCfgBtn" title="Settings">⚙</button><button id="enditClose" title="Close">✕</button></header>
      <div class="cfg" id="enditCfg">
        <label>Brain</label><select id="enditModel"></select>
        <div id="enditKeyBox" style="display:none"><label>Claude API key (kept only in this browser)</label>
          <input id="enditKey" type="password" placeholder="sk-ant-..." autocomplete="off"></div>
        <div id="enditCfgNote"></div>
      </div>
      <div class="who" id="enditWho"></div>
      <div class="msgs" id="enditMsgs"></div>
      <div class="chips" id="enditChips"></div>
      <form id="enditForm"><textarea id="enditIn" placeholder="${L('Ask about any place, e.g. Is Tsafe safe this week?', 'Tambaya game da kowane wuri, misali: Tsafe lafiya take wannan makon?')}" rows="1"></textarea><button id="enditSend">${L('Send', 'Aika')}</button></form>
    </div>`);
  const SUGGEST = HA ? ['Wadanne wurare ne suka fi hadari yau?', 'Me ya faru a kwanaki 7 da suka wuce?', 'Gusau lafiya take wannan makon?',
                        'Labarin nasara: an ceto mutane?', 'Mutane nawa ne har yanzu ba a gani ba?'] : ['Which places are most at risk today?', 'What happened in the last 7 days?', 'Is Gusau safe this week?',
                   'Any kidnappings near Kachia?', 'Search the news for new attacks in Zamfara', 'How accurate are the predictions?'];
  let info = null, history = [], busy = false;

  function md(t) {      // tiny, safe markdown: escape first, then bold/italic/links/lists
    let h = esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/(^|[\s(])_(.+?)_(?=[\s).,]|$)/gm, '$1<i>$2</i>')
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
      .replace(/(^|[\s(])(https?:\/\/[^\s)<]+)/g, '$1<a href="$2" target="_blank" rel="noopener">link</a>');
    h = h.replace(/(?:^|\n)((?:[-•*] .*(?:\n|$))+)/g, (m, list) => '<ul>' + list.trim().split('\n').map(l => '<li>' + l.replace(/^[-•*] /, '') + '</li>').join('') + '</ul>');
    return h.replace(/\n/g, '<br>');
  }
  function add(role, html, meta) {
    const d = document.createElement('div'); d.className = 'm ' + (role === 'user' ? 'u' : 'a');
    d.innerHTML = html + (meta ? `<div class="meta">${meta}</div>` : '');
    $('enditMsgs').appendChild(d); $('enditMsgs').scrollTop = 1e9; return d;
  }
  function chips() { $('enditChips').innerHTML = history.length ? '' : SUGGEST.map(s => `<button type="button">${esc(s)}</button>`).join(''); }
  function brain() { return store.get('brain') || 'auto'; }
  function describe() {
    const b = brain();
    if (!info) return 'EndIt needs the BADbandit launcher (server.py) to answer.';
    if (b === 'claude') return `Using Claude (${info.claude_model}). Questions are sent to Anthropic.`;
    if (b === 'rules') return 'Answering straight from the data (no AI model).';
    if (!info.ollama_running) return 'Ollama is not running: answering from the data only. Open Ollama for smarter answers.';
    const m = b.startsWith('ollama:') ? b.slice(7) : info.ollama_default;
    return `Using ${m} on this computer (free, private).`;
  }
  function fillModels() {
    const sel = $('enditModel'); sel.innerHTML = '';
    sel.add(new Option(info && info.ollama_default ? `Automatic (${info.ollama_default})` : 'Automatic', 'auto'));
    (info ? info.ollama_models : []).forEach(m => sel.add(new Option(`Local: ${m}`, 'ollama:' + m)));
    sel.add(new Option('Claude (needs API key, paid)', 'claude'));
    sel.add(new Option('No model: answer from the data only', 'rules'));
    sel.value = [...sel.options].some(o => o.value === brain()) ? brain() : 'auto';
    $('enditKeyBox').style.display = sel.value === 'claude' ? '' : 'none';
    $('enditKey').value = store.get('claudeKey') || '';
    $('enditCfgNote').innerHTML = !info ? '' : !info.ollama_running
      ? 'No local models found. Install the free <a href="https://ollama.com" target="_blank" rel="noopener">Ollama</a> app and run <code>ollama pull qwen3</code> (or gemma3), then reopen EndIt.'
      : `${info.ollama_models.length} local model(s) found.` + (sel.value === 'claude' && !info.claude_package ? '<br>To use Claude, first run <code>pip3 install anthropic</code> in Terminal.' : '');
    $('enditWho').textContent = describe();
  }
  async function loadInfo() {
    try { const r = await fetch('/api/models'); info = r.ok ? await r.json() : null; } catch (e) { info = null; }
    fillModels();
  }
  async function send(text) {
    text = (text || '').trim(); if (!text || busy) return;
    busy = true; $('enditSend').disabled = true;
    history.push({ role:'user', content:text }); add('user', esc(text)); chips(); $('enditIn').value = '';
    const wait = add('assistant', '<span class="dots">Thinking</span>');
    const b = brain(), body = { messages: history,
      provider: b === 'claude' ? 'claude' : b === 'rules' ? 'rules' : b.startsWith('ollama:') ? 'ollama' : 'auto',
      model: b.startsWith('ollama:') ? b.slice(7) : null, api_key: b === 'claude' ? store.get('claudeKey') : null };
    try {
      const r = await fetch('/api/chat', { method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify(body) });
      if (!r.ok) throw new Error('HTTP ' + r.status);
      const out = await r.json();
      history.push({ role:'assistant', content: out.reply });
      const who = out.provider === 'ollama' ? out.model : out.provider === 'claude' ? 'Claude' : 'data only';
      wait.innerHTML = md(out.reply) + (out.note ? `<div class="note">${esc(out.note)}</div>` : '')
        + `<div class="meta">${esc(who)}${out.tools && out.tools.length ? ' · looked at: ' + esc([...new Set(out.tools)].join(', ').replace(/_/g, ' ')) : ''}</div>`;
    } catch (e) {
      history.pop();
      wait.innerHTML = 'EndIt could not be reached. Start the map with <b>Start BADbandit.command</b> (it runs EndIt), then reload this page.';
    }
    busy = false; $('enditSend').disabled = false; $('enditMsgs').scrollTop = 1e9; $('enditIn').focus();
  }
  function open(q) {
    $('endit').classList.add('open'); $('enditBtn').style.display = 'none';
    if (!$('enditMsgs').children.length) add('assistant', md(L('Hello, I am **EndIt**. Ask me where attacks are happening, how risky a place is today or this week, or ask me to search the news. You can write in English, Hausa or Pidgin.',
      'Sannu, ni ne **EndIt**. Tambaye ni inda ake kai hare-hare, yadda wuri yake da hadari yau ko wannan makon, ko in nemo sabbin labarai. Kana iya rubutu da Hausa, Turanci ko Pidgin.')));
    if (q) send(q); else $('enditIn').focus();
  }
  $('enditBtn').onclick = () => open();
  $('enditClose').onclick = () => { $('endit').classList.remove('open'); $('enditBtn').style.display = ''; };
  $('enditCfgBtn').onclick = () => $('enditCfg').classList.toggle('open');
  $('enditNew').onclick = () => { history = []; $('enditMsgs').innerHTML = ''; chips(); open(); };
  $('enditModel').onchange = e => { store.set('brain', e.target.value); fillModels(); };
  $('enditKey').onchange = e => { store.set('claudeKey', e.target.value.trim() || null); };
  $('enditChips').onclick = e => { if (e.target.tagName === 'BUTTON') send(e.target.textContent); };
  $('enditForm').onsubmit = e => { e.preventDefault(); send($('enditIn').value); };
  $('enditIn').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send($('enditIn').value); } };
  document.addEventListener('click', e => { const a = e.target.closest && e.target.closest('.ask-endit'); if (a) { e.preventDefault(); open(a.dataset.q); } });
  window.EndIt = { ask: open };
  chips(); loadInfo();
})();
