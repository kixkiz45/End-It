// "Report an attack" form, the Hausa / English switch, and the review reminder.
(function () {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
  const lang = (() => { try { return localStorage.getItem('bb.lang') || 'en'; } catch (e) { return 'en'; } })();
  const T = (en, ha) => lang === 'ha' ? ha : en;   // Hausa wording: please have a native speaker review

  const lb = $('bLang');
  if (lb) { lb.textContent = lang === 'ha' ? 'English' : 'Hausa';
    lb.onclick = () => { try { localStorage.setItem('bb.lang', lang === 'ha' ? 'en' : 'ha'); } catch (e) {} location.reload(); }; }

  const TYPES = [['attack', 'Attack on a village or road', 'Hari a ƙauye ko hanya'], ['kidnapping', 'Kidnapping', 'Garkuwa da mutane'],
    ['killing', 'People killed', 'An kashe mutane'], ['arson', 'Houses burnt', 'An ƙone gidaje'], ['cattle_rustling', 'Cattle stolen', 'Satar shanu'],
    ['gunfire', 'Gunfire heard', 'An ji harbe-harbe'], ['sighting', 'Armed men seen moving', 'An ga ’yan bindiga suna wucewa'],
    ['displacement', 'People fleeing', 'Mutane suna gudu'], ['bombing', 'Explosion / bomb', 'Fashewa / bam'],
    ['rescue', 'Kidnap victims freed or rescued', 'An sako ko an ceto waɗanda aka sace']];
  const css = document.createElement('style');
  css.textContent = `#rep{position:fixed;inset:0;background:rgba(5,8,12,.55);backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);z-index:20;display:none;align-items:center;justify-content:center;padding:12px}
  #rep.open{display:flex;animation:repFade .2s ease} @keyframes repFade{from{opacity:0}to{opacity:1}} @keyframes repUp{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
  #rep .box{background:var(--surface);color:var(--text);border:1px solid var(--border-2);border-radius:18px;width:min(460px,100%);max-height:92vh;overflow:auto;padding:20px 20px 16px;font:13.5px/1.5 var(--font);box-shadow:var(--shadow);animation:repUp .25s cubic-bezier(.2,.7,.2,1)}
  #rep h3{margin:0 0 4px;font-size:19px;font-weight:750;letter-spacing:-.2px} #rep label{display:block;margin:12px 0 4px;color:var(--text-2);font-size:12px;font-weight:550}
  #rep input,#rep select,#rep textarea{width:100%;box-sizing:border-box;background:var(--surface-2);color:var(--text);border:1px solid var(--border-2);border-radius:10px;padding:10px;font:inherit}
  #rep input:focus,#rep select:focus,#rep textarea:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 3px var(--brand-soft)}
  #rep textarea{height:76px;resize:vertical} #rep .row2{display:flex;gap:10px} #rep .row2>div{flex:1}
  #rep .btns{display:flex;gap:10px;margin-top:16px} #rep .btns button{flex:1;padding:12px;border-radius:12px;border:0;font-weight:700;font-size:14px;cursor:pointer}
  #rep .send{background:linear-gradient(180deg,var(--danger-2),var(--danger));color:#fff;box-shadow:0 6px 18px rgba(229,72,77,.28)} #rep .cancel{background:var(--surface-3);color:var(--text)}
  #rep .pick{width:auto;margin-top:6px;padding:8px 12px;background:var(--surface-2);color:var(--text);border:1px solid var(--border-2);border-radius:10px;cursor:pointer}
  #rep .msg{margin-top:10px;font-size:12.5px} #rep .sub{color:var(--text-2);font-size:12px}
  #pickBanner{position:absolute;top:64px;left:50%;transform:translateX(-50%);background:var(--danger);color:#fff;padding:9px 16px;border-radius:999px;z-index:9;display:none;font-weight:600;box-shadow:var(--shadow)}`;
  document.head.appendChild(css);
  document.body.insertAdjacentHTML('beforeend', `<div id="rep" role="dialog" aria-label="Report an attack"><div class="box">
    <h3>📣 ${T('Report an attack', 'Kai rahoton hari')}</h3>
    <div class="sub">${T('A trusted person checks your report before it appears on the map or is sent as an alert to people nearby. In an emergency call 112 first.',
      'Wani amintacce zai duba rahotonka kafin ya bayyana a taswira ko a aika gargaɗi ga mutanen da ke kusa. Idan akwai gaggawa, ku kira 112 tukuna.')}</div>
    <label>${T('What happened?', 'Me ya faru?')}</label><select id="rType"><option value="">${T('Choose…', 'Zaɓi…')}</option>
      ${TYPES.map(([v, en, ha]) => `<option value="${v}">${esc(T(en, ha))}</option>`).join('')}</select>
    <label>${T('Where? (village, LGA, state)', 'A ina? (ƙauye, ƙaramar hukuma, jiha)')}</label>
    <input id="rPlace" list="lgaList" placeholder="${T('e.g. Dansadau, Maru LGA, Zamfara', 'misali Dansadau, Maru, Zamfara')}" autocomplete="off">
    <button type="button" class="pick" id="rPick">📍 ${T('Pick the place on the map', 'Zaɓi wurin a taswira')}</button> <span class="sub" id="rPicked"></span>
    <label>${T('When?', 'Yaushe?')}</label><input id="rWhen" type="datetime-local">
    <div class="row2"><div><label>${T('People killed (if known)', 'Mutanen da aka kashe (idan an sani)')}</label><input id="rKilled" type="number" min="0" inputmode="numeric"></div>
      <div><label>${T('People kidnapped (if known)', 'Mutanen da aka sace (idan an sani)')}</label><input id="rKid" type="number" min="0" inputmode="numeric"></div></div>
    <label>${T('What did you see or hear?', 'Me ka gani ko ka ji?')}</label><textarea id="rText" maxlength="1500"></textarea>
    <label>${T('Phone number, so a reviewer can check with you (optional, never shown)', 'Lambar waya don a tabbatar da kai (ba dole ba, ba za a nuna ta ba)')}</label>
    <input id="rContact" type="tel" maxlength="40" inputmode="tel">
    <div class="btns"><button class="cancel" id="rCancel">${T('Cancel', 'Soke')}</button><button class="send" id="rSend">${T('Send report', 'Aika rahoto')}</button></div>
    <div class="msg" id="rMsg"></div></div></div><div id="pickBanner">${T('Tap the map where it happened', 'Taɓa taswira inda abin ya faru')}</div>`);
  if (typeof map === 'undefined') $('rPick').style.display = 'none';   // pages without a map (Stories)
  let picked = null, picking = false;
  const pad = n => String(n).padStart(2, '0');
  function open(e) {
    if (e) e.preventDefault();
    const d = new Date(); $('rWhen').value = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    $('rMsg').textContent = ''; $('rep').classList.add('open');
  }
  document.querySelectorAll('.report-btn').forEach(b => b.addEventListener('click', open));
  $('rCancel').onclick = () => $('rep').classList.remove('open');
  $('rPick').onclick = () => {
    if (typeof map === 'undefined') return;
    picking = true; $('rep').classList.remove('open'); $('pickBanner').style.display = 'block';
    document.getElementById('mapwrap').scrollIntoView({ behavior:'smooth' });
    map.once('click', e => { picking = false; picked = { lat: +e.lngLat.lat.toFixed(4), lon: +e.lngLat.lng.toFixed(4) };
      $('pickBanner').style.display = 'none'; $('rPicked').textContent = `${picked.lat}, ${picked.lon} ✓`;
      setTimeout(() => { document.querySelectorAll('.maplibregl-popup').forEach(p => p.remove()); $('rep').classList.add('open'); }, 50); });
  };
  $('rSend').onclick = async () => {
    const place = $('rPlace').value.trim(), m = place.match(/^(.+?) \((.+)\)$/);   // "Tsafe (Zamfara)" from the LGA list
    const body = { type: $('rType').value, place, lga: m ? m[1] : '', state: m ? m[2] : '', when: $('rWhen').value,
      killed: $('rKilled').value, kidnapped: $('rKid').value, text: $('rText').value, contact: $('rContact').value, lang,
      lat: picked && picked.lat, lon: picked && picked.lon };
    if (!body.type) return $('rMsg').textContent = T('Choose what happened.', 'Zaɓi abin da ya faru.');
    if (!place && !picked) return $('rMsg').textContent = T('Say where, or pick the place on the map.', 'Faɗi wurin, ko zaɓi shi a taswira.');
    $('rSend').disabled = true;
    try {
      const r = await fetch('/api/report', { method:'POST', headers:{ 'Content-Type':'application/json' }, body: JSON.stringify(body) });
      const out = await r.json().catch(() => ({}));
      if (r.ok && out.ok) {
        $('rMsg').innerHTML = `✅ ${T('Thank you. Your report was received and will be checked before it is shown.', 'Mun gode. An karɓi rahotonka, za a duba shi kafin a nuna shi.')}`;
        ['rType', 'rPlace', 'rKilled', 'rKid', 'rText', 'rContact'].forEach(id => $(id).value = ''); picked = null; $('rPicked').textContent = '';
        setTimeout(() => $('rep').classList.remove('open'), 2500);
      } else $('rMsg').textContent = out.message || T('Could not send. Try again.', 'Ba a iya aikawa ba. Sake gwadawa.');
    } catch (e) { $('rMsg').textContent = T('Could not reach End It. Open the map with the launcher, then try again.', 'Ba a sami End It ba. Buɗe taswira da launcher, sannan a sake gwadawa.'); }
    $('rSend').disabled = false;
  };
  // reminder for the person running End It: reports waiting for review
  fetch('/api/models').then(r => r.ok ? r.json() : null).then(info => {
    if (info && info.pending_reports && $('reviewNote'))
      $('reviewNote').innerHTML = `<p style="margin:8px 0 0"><a href="review.html">📝 ${info.pending_reports} ${T('community report(s) waiting for your review', 'rahoto(n) al’umma suna jiran dubawa')}</a></p>`;
  }).catch(() => {});
})();
