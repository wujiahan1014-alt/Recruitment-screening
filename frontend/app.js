/* ============================================================
   招聘筛选助手 · 前端交互
   零依赖原生 JS：SSE 流式对话 / 职位列表 / 两维匹配进度条 / 简历上传
   ============================================================ */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const SESSION = 'default';

  const state = {
    jobs: [],
    currentJobId: null,
    matchRows: [],
    streaming: false,
    busy: false,
  };

  /* ------------------------------------------------------------ 工具函数 */
  const esc = (s) => String(s ?? '')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

  const scoreClass = (v) => (v >= 85 ? 'a' : v >= 70 ? 'b' : v >= 55 ? 'c' : 'd');
  const num = (v) => (v === null || v === undefined ? '—' : Math.round(v));

  function toast(msg, kind = '') {
    const el = document.createElement('div');
    el.className = 'toast ' + kind;
    el.innerHTML = `<i></i><span>${esc(msg)}</span>`;
    $('toastWrap').appendChild(el);
    setTimeout(() => {
      el.style.transition = 'opacity .3s, transform .3s';
      el.style.opacity = '0';
      el.style.transform = 'translateY(-10px)';
      setTimeout(() => el.remove(), 320);
    }, 2800);
  }

  async function api(path, opts) {
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
    return data;
  }

  /* ============================================================ 顶部统计 */
  async function loadStats() {
    try {
      const s = await api('/stats');
      $('statJobs').textContent = s.jobs;
      $('statResumes').textContent = s.resumes;
      $('statMatches').textContent = s.matches;
      $('statInterviews').textContent = s.interviews;
      $('llmBadge').classList.toggle('on', !!s.llm_enabled);
      $('llmText').textContent = s.llm_enabled ? '大模型已接入' : '规则引擎';
    } catch (e) { /* 静默 */ }
  }

  /* ============================================================ 职位列表 */
  async function loadJobs(keepSelection = true) {
    const data = await api('/job/list');
    state.jobs = data.jobs || [];
    $('jobCount').textContent = state.jobs.length;

    const host = $('jobsList');
    if (!state.jobs.length) {
      host.innerHTML = '<div class="empty"><b>暂无职位</b>点上方「+ 录入职位」，粘贴 JD 即可</div>';
      return;
    }
    host.innerHTML = state.jobs.map((j) => `
      <div class="job-item ${j.id === state.currentJobId ? 'active' : ''}" data-id="${j.id}">
        <div class="job-item-top">
          <b title="${esc(j.job_name)}">${esc(j.job_name)}</b>
          <span class="job-salary">${esc(j.salary_text || '面议')}</span>
        </div>
        <div class="job-item-bottom">
          <span class="badge ${j.status === '在招' ? '' : 'pause'}">${esc(j.status)}</span>
          <span class="badge cnt">${j.match_count || 0} 位候选人</span>
        </div>
        <div class="job-item-skills">${esc((j.skills || []).join(' · '))}</div>
      </div>`).join('');

    host.querySelectorAll('.job-item').forEach((el) => {
      el.addEventListener('click', () => {
        const id = Number(el.dataset.id);
        if (id === state.currentJobId) return;
        loadMatches(id);
      });
    });

    const stillThere = keepSelection && state.jobs.some((j) => j.id === state.currentJobId);
    if (!stillThere) await loadMatches(state.jobs[0].id);
  }

  /* ==================================================== 右下：候选人匹配 */
  async function loadMatches(jobId) {
    state.currentJobId = jobId;
    document.querySelectorAll('.job-item').forEach((el) => {
      el.classList.toggle('active', Number(el.dataset.id) === jobId);
    });

    $('matchList').innerHTML = '<div class="empty"><span class="loading-dots"><i></i><i></i><i></i></span></div>';
    let data;
    try {
      data = await api(`/match/list?job_id=${jobId}`);
    } catch (e) {
      $('matchList').innerHTML = `<div class="empty"><b>加载失败</b>${esc(e.message)}</div>`;
      return;
    }
    state.matchRows = data.rows || [];
    $('matchJobTag').textContent = data.job ? data.job.job_name : '—';
    $('matchJobTag').title = data.job ? `${data.job.job_name}（${data.job.salary_text}）` : '';
    renderMatchList();
  }

  function renderMatchList() {
    const host = $('matchList');
    if (!state.matchRows.length) {
      host.innerHTML = '<div class="empty"><b>还没有候选人</b>点右上角「上传简历」，解析入库后自动算好两维匹配度</div>';
      return;
    }
    host.innerHTML = state.matchRows.map((r, i) => mrowHtml(r, i)).join('');

    host.querySelectorAll('.mrow').forEach((el) => {
      el.addEventListener('click', (ev) => {
        if (ev.target.closest('.mini-btn')) return;
        const det = el.querySelector('.m-detail');
        det.classList.toggle('show');
        el.classList.toggle('active', det.classList.contains('show'));
      });
    });
    host.querySelectorAll('[data-ask]').forEach((btn) => {
      btn.addEventListener('click', (ev) => {
        ev.stopPropagation();
        send(btn.dataset.ask);
      });
    });
  }

  function mrowHtml(r, i) {
    const cls = scoreClass(r.total_score);
    const evi = (r.evidence || [])[0];
    return `
    <div class="mrow" data-resume="${r.resume_id}" data-index="${i}">
      <div class="mrow-top">
        <div class="m-avatar ${cls === 'a' ? 'a' : cls === 'b' ? 'b' : ''}">${esc(r.name.slice(0, 1))}</div>
        <div class="m-info">
          <b>${esc(r.name)}</b>
          <span>${esc(r.current_title || '—')} · ${r.years ? r.years + '年' : '年限未填'} · 期望 ${esc(r.expect_salary || '面议')}</span>
        </div>
        <div class="m-score">
          <b class="s-${cls}">${num(r.total_score)}%</b>
          <small>总匹配度</small>
        </div>
      </div>

      <div class="m-bar-row">
        <div class="bar"><i class="${barCls(r.total_score)}" style="width:${Math.min(100, r.total_score)}%"></i></div>
        <span class="m-sub">技术 ${num(r.tech_score)} · 项目 ${num(r.project_score)}</span>
      </div>

      <div class="m-detail">
        <div class="reason">${esc(r.reason)}</div>
        ${evi ? `<div class="evi"><b>《${esc(evi.project)}》</b>${esc(evi.period ? '（' + evi.period + '）' : '')}${esc(evi.quote || '')}</div>` : ''}
        ${skillChips(r)}
        <div class="m-actions">
          <button class="mini-btn primary" data-ask="约 ${esc(r.name)} 面试">约面试</button>
          <button class="mini-btn" data-ask="${esc(r.name)} 适合哪些岗位？">看适配岗位</button>
        </div>
      </div>
    </div>`;
  }

  const barCls = (v) => `lvl-${scoreClass(v)}`;

  function skillChips(r) {
    const hit = (r.hit_skills || []).map((s) => `<span class="chip-s">${esc(s)}</span>`).join('');
    const trans = (r.transferable_skills || []).map((s) => `<span class="chip-s trans">${esc(s)}·可迁移</span>`).join('');
    const miss = (r.missing_skills || []).map((s) => `<span class="chip-s miss">${esc(s)}</span>`).join('');
    if (!hit && !trans && !miss) return '';
    return `
      <div class="chips-label">技术点命中 / 可迁移 / 缺口</div>
      <div class="chips">${hit}${trans}${miss}</div>`;
  }

  /* ============================================================ 对话区 */
  function addMsg(role, html = '') {
    const wrap = document.createElement('div');
    wrap.className = 'msg ' + role;
    wrap.innerHTML = `
      <div class="avatar">${role === 'user' ? '我' : '聘'}</div>
      <div class="bubble-wrap">${html ? `<div class="bubble">${html}</div>` : ''}</div>`;
    $('chatInner').appendChild(wrap);
    scrollChat();
    return wrap.querySelector('.bubble-wrap');
  }

  /** 助手回合：先挂一个"思考中"，有内容后自动移除 */
  function addAssistantTurn() {
    const wrap = addMsg('assistant', '<span class="loading-dots thinking"><i></i><i></i><i></i></span>');
    return wrap;
  }

  const dropThinking = (wrap) => {
    wrap.querySelector('.thinking')?.closest('.bubble')?.remove();
  };

  function getOrCreateBubble(wrap) {
    let bubble = wrap.querySelector('.bubble');
    if (!bubble) {
      bubble = document.createElement('div');
      bubble.className = 'bubble';
      wrap.appendChild(bubble);
    }
    return bubble;
  }

  function scrollChat() {
    const s = $('chatScroll');
    s.scrollTop = s.scrollHeight;
  }

  function welcome() {
    $('chatInner').innerHTML = `
      <div class="welcome">
        <h2>把 JD 丢进来，我帮你找人</h2>
        <p>职位点右栏「+ 录入职位」粘贴 JD 即可入库；简历在页面上传后自动解析，技能与项目经历分列存储，两维匹配度当场算好。</p>
        <ul>
          <li><b>1</b><span>问「后端开发工程师有哪些合适的人选」→ 多候选人对比，每人给出<b style="color:#1d4ed8">技术点匹配度</b>与<b style="color:#1d4ed8">项目匹配度</b>两个分项</span></li>
          <li><b>2</b><span>问「李静适合哪些岗位」→ 反向给出这位候选人的岗位适配排行</span></li>
          <li><b>3</b><span>说「约张伟面试」→ 时间没给全我会追问，收齐才落库</span></li>
        </ul>
        <div class="tip">推荐理由全部引用简历里的真实项目与技术名，不做无依据的夸奖。</div>
      </div>`;
  }

  /* -------------------------------------------------- SSE 流式发送 */
  async function send(text) {
    if (state.busy) { toast('还在处理上一条，请稍候'); return; }
    if (!text.trim()) return;
    state.busy = true;
    $('sendBtn').disabled = true;
    $('input').disabled = true;

    if ($('chatInner').querySelector('.welcome')) $('chatInner').innerHTML = '';
    addMsg('user', esc(text));
    const wrap = addAssistantTurn();

    let textBuf = '';
    try {
      const res = await fetch('/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, session_id: SESSION }),
      });
      if (!res.ok || !res.body) throw new Error('对话服务不可用');

      const reader = res.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buf = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop();
        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith('data:')) continue;
          let ev;
          try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }
          handleEvent(ev, wrap);
        }
      }
    } catch (e) {
      dropThinking(wrap);
      getOrCreateBubble(wrap).textContent = '出错了：' + e.message;
    } finally {
      dropThinking(wrap);
      if (!wrap.querySelector('.bubble') && !wrap.querySelector('.cand-card, .ask-card, .ok-card')) {
        getOrCreateBubble(wrap).textContent = '（没有返回内容）';
      }
      wrap.querySelectorAll('.caret').forEach((c) => c.remove());
      state.busy = false;
      $('sendBtn').disabled = false;
      $('input').disabled = false;
      $('input').focus();
      scrollChat();
      loadStats();
    }
  }

  function handleEvent(ev, wrap) {
    switch (ev.type) {
      case 'tool_call': {
        dropThinking(wrap);
        const card = document.createElement('div');
        card.className = 'tool-card';
        card.innerHTML = `
          <div class="tool-line"><span class="tool-ic">⚙</span>
            ${esc(ev.label || ev.tool)} <span class="tool-name">${esc(ev.tool)}</span></div>
          <div class="tool-args">${esc(JSON.stringify(ev.args))}</div>`;
        wrap.appendChild(card);
        scrollChat();
        break;
      }
      case 'tool_result': {
        const cards = wrap.querySelectorAll('.tool-card');
        const card = cards[cards.length - 1];
        if (card) {
          if (ev.ok === false) card.classList.add('bad');
          card.insertAdjacentHTML('beforeend', `<div class="tool-brief">${esc(ev.brief || '')}</div>`);
        }
        scrollChat();
        break;
      }
      case 'delta': {
        dropThinking(wrap);
        const bubble = getOrCreateBubble(wrap);
        bubble.querySelectorAll('.caret').forEach((c) => c.remove());
        bubble.appendChild(document.createTextNode(ev.text));
        const caret = document.createElement('span');
        caret.className = 'caret';
        bubble.appendChild(caret);
        scrollChat();
        break;
      }
      case 'payload':
        dropThinking(wrap);
        renderPayload(ev, wrap);
        break;
      default:
        break;
    }
  }

  function renderPayload(ev, wrap) {
    const host = document.createElement('div');
    if (ev.kind === 'candidates') host.innerHTML = candidatesCard(ev.data);
    else if (ev.kind === 'resume_fit') host.innerHTML = resumeFitCard(ev.data);
    else if (ev.kind === 'need_time') host.innerHTML = needTimeCard(ev.data);
    else if (ev.kind === 'interview') host.innerHTML = interviewCard(ev.data);
    else if (ev.kind === 'job') host.innerHTML = jobCard(ev.data);
    else if (ev.kind === 'hint') host.innerHTML = hintCard(ev.data);
    if (!host.firstElementChild) return;

    wrap.appendChild(host.firstElementChild);

    wrap.querySelectorAll('.cand-row').forEach((row) => {
      row.onclick = () => {
        const box = row.parentElement.querySelector(`.reason-box[data-for="${row.dataset.i}"]`);
        if (box) box.classList.toggle('show');
      };
    });
    wrap.querySelectorAll('[data-ask]').forEach((b) => {
      b.onclick = (e2) => { e2.stopPropagation(); send(b.dataset.ask); };
    });
    wrap.querySelectorAll('[data-jump]').forEach((b) => {
      b.onclick = () => { loadJobs(true).then(() => loadMatches(Number(b.dataset.jump))); };
    });
    scrollChat();
  }

  /* -------------------------------------------------- 各类卡片模板 */
  function candidatesCard(d) {
    const job = d.job || {};
    const rows = d.rows || [];
    return `
    <div class="cand-card">
      <div class="cand-card-head">
        <h3>${esc(job.job_name || '')}</h3>
        <span class="tag">${esc(job.salary_text || '')}</span>
        <span class="tag ${job.status === '在招' ? 'ok' : 'pause'}">${esc(job.status || '')}</span>
        <span class="tag">${rows.length} 位候选人</span>
        ${job.id ? `<button class="mini-btn" data-jump="${job.id}" style="margin-left:auto">在右栏打开</button>` : ''}
      </div>
      <div class="cand-card-body">
        ${rows.map((r, i) => candRow(r, i)).join('')}
      </div>
    </div>`;
  }

  function candRow(r, i) {
    const cls = scoreClass(r.total_score);
    const evi = (r.evidence || [])[0];
    return `
    <div class="cand-row" data-i="${i}">
      <div class="cand-rank ${i === 0 ? 'top1' : ''}">${i + 1}</div>
      <div style="min-width:0">
        <div class="cand-name-line">
          <b>${esc(r.name)}</b>
          <span>${r.years ? r.years + '年' : ''} · ${esc(r.current_title || '—')} · 期望 ${esc(r.expect_salary || '面议')}</span>
        </div>
        <div class="cand-bar-row">
          <div class="bar"><i class="${barCls(r.total_score)}" style="width:${Math.min(100, r.total_score)}%"></i></div>
        </div>
        <div class="sub-bar-row">
          <span class="sub-item"><em>技术</em><span class="bar"><i class="lvl-tech" style="width:${Math.min(100, r.tech_score)}%"></i></span><span>${num(r.tech_score)}</span></span>
          <span class="sub-item"><em>项目</em><span class="bar"><i class="lvl-proj" style="width:${Math.min(100, r.project_score)}%"></i></span><span>${num(r.project_score)}</span></span>
        </div>
      </div>
      <div class="cand-score">
        <b class="s-${cls}">${num(r.total_score)}%</b>
        <small>总匹配度</small>
      </div>
    </div>
    <div class="reason-box" data-for="${i}">
      ${esc(r.reason)}
      ${evi ? `<div class="quote"><b>《${esc(evi.project)}》</b>${esc(evi.period ? '（' + evi.period + '）' : '')}${esc(evi.quote || '')}</div>` : ''}
      ${skillChips(r)}
      <div class="m-actions">
        <button class="mini-btn primary" data-ask="约 ${esc(r.name)} 面试">约 ${esc(r.name)} 面试</button>
      </div>
    </div>`;
  }

  function resumeFitCard(d) {
    const r = d.resume || {};
    const rows = d.rows || [];
    return `
    <div class="cand-card">
      <div class="cand-card-head">
        <h3>${esc(r.name)} · 岗位适配排行</h3>
        <span class="tag">${r.years ? r.years + '年' : ''}</span>
        <span class="tag">${esc(r.current_title || '—')}</span>
      </div>
      <div class="cand-card-body">
        ${rows.map((f, i) => `
          <div class="cand-row" data-i="${i}">
            <div class="cand-rank ${i === 0 ? 'top1' : ''}">${i + 1}</div>
            <div style="min-width:0">
              <div class="cand-name-line">
                <b>${esc(f.job_name)}</b>
                <span>${esc(f.salary_text)} · ${esc(f.status)}</span>
              </div>
              <div class="cand-bar-row">
                <div class="bar"><i class="${barCls(f.total_score)}" style="width:${Math.min(100, f.total_score)}%"></i></div>
              </div>
              <div class="sub-bar-row">
                <span class="sub-item"><em>技术</em><span class="bar"><i class="lvl-tech" style="width:${Math.min(100, f.tech_score)}%"></i></span><span>${num(f.tech_score)}</span></span>
                <span class="sub-item"><em>项目</em><span class="bar"><i class="lvl-proj" style="width:${Math.min(100, f.project_score)}%"></i></span><span>${num(f.project_score)}</span></span>
              </div>
            </div>
            <div class="cand-score">
              <b class="s-${scoreClass(f.total_score)}">${num(f.total_score)}%</b>
              <small>总匹配度</small>
            </div>
          </div>
          <div class="reason-box" data-for="${i}">
            ${esc(f.reason)}
            ${skillChips(f)}
            <div class="m-actions">
              <button class="mini-btn" data-jump="${f.job_id}">在右栏打开</button>
              <button class="mini-btn primary" data-ask="约 ${esc(r.name)} 面试，${esc(f.job_name)}">约 ${esc(r.name)} 面试</button>
            </div>
          </div>`).join('')}
      </div>
    </div>`;
  }

  function needTimeCard(d) {
    return `
    <div class="ask-card">
      <div class="q"><i>?</i><span>${esc(d.question)}</span></div>
      <div class="missing">${(d.missing || []).map((m) => `<span>缺 ${esc(m)}</span>`).join('')}</div>
      ${d.received ? `<div class="hint-line">已收到：「${esc(d.received)}」</div>` : ''}
      ${(d.issues || []).length ? `<div class="hint-line">${esc(d.issues.join('；'))}</div>` : ''}
    </div>`;
  }

  function interviewCard(d) {
    const snap = d.match_snapshot || {};
    return `
    <div class="ok-card">
      <div class="head"><i>✓</i>面试已落库</div>
      <div class="ok-grid">
        <div><em>候选人</em><b>${esc(d.resume?.name || '')}</b></div>
        <div><em>职位</em><b>${esc(d.job?.job_name || '')}</b></div>
        <div><em>时间</em><b>${esc(d.display || d.interview_time || '')}</b></div>
        <div><em>状态</em><b>${esc(d.status || '待面试')}</b></div>
        ${snap.total_score != null ? `<div><em>匹配度</em><b>技术 ${num(snap.tech_score)} / 项目 ${num(snap.project_score)}</b></div>` : ''}
      </div>
    </div>`;
  }

  function jobCard(j) {
    return `
    <div class="cand-card">
      <div class="cand-card-head">
        <h3>${esc(j.job_name)}</h3>
        <span class="tag">${esc(j.salary_text)}</span>
        <span class="tag ${j.status === '在招' ? 'ok' : 'pause'}">${esc(j.status)}</span>
      </div>
      <div class="reason-box show" style="margin:10px">
        ${esc(j.requirements || '')}
        <div class="chips" style="margin-top:9px">${(j.skills || []).map((s) => `<span class="chip-s">${esc(s)}</span>`).join('')}</div>
      </div>
    </div>`;
  }

  function hintCard(d) {
    return `
    <div class="cand-card">
      <div class="cand-card-head"><h3>${esc(d.title || '请选择')}</h3></div>
      <div class="cand-card-body">
        <div class="chips" style="padding:6px 10px 10px">
          ${(d.options || []).map((o) => `<button class="chip" data-ask="${esc(o)} 有哪些人选？">${esc(o)}</button>`).join('')}
        </div>
      </div>
    </div>`;
  }

  /* ============================================================ 职位录入 */
  const openDrawer = () => {
    $('drawerMask').classList.add('show');
    $('drawer').classList.add('show');
  };

  function showJobForm() {
    $('drawerTitle').textContent = '录入职位';
    $('drawerBody').innerHTML = `
      <div class="note-card">
        <i>i</i>
        <span>把 JD 全文粘进来即可，我会自动拆出<b>职位名 · 薪资 · 技能关键词 · 岗位要求</b>。
        技能关键词与简历解析共用同一套技术词表，两边能直接对齐打分。也可在下方手工覆盖。</span>
      </div>

      <div class="sec">
        <div class="sec-title">JD 全文</div>
        <textarea class="form-input" id="jdText" rows="9" placeholder="岗位名称：后端开发工程师&#10;工作地点：北京&#10;薪资范围：25-40K·14薪&#10;&#10;岗位职责：&#10;1. 负责交易链路核心服务的架构设计与开发…&#10;&#10;任职要求：&#10;1. 熟悉 Java、Spring Boot、MySQL、Redis…"></textarea>
      </div>

      <div class="sec">
        <div class="sec-title">手工填写（优先级高于自动识别）</div>
        <label class="form-field">
          <span>职位名称</span>
          <input class="form-input" id="fJobName" placeholder="留空则从 JD 中识别">
        </label>
        <div class="form-row">
          <label class="form-field"><span>薪资范围</span>
            <input class="form-input" id="fSalary" placeholder="如 25-40K"></label>
          <label class="form-field"><span>状态</span>
            <select class="form-input" id="fStatus"><option>在招</option><option>暂停</option></select></label>
        </div>
        <label class="form-field">
          <span>技能关键词（逗号或空格分隔）</span>
          <input class="form-input" id="fSkills" placeholder="Java、MySQL、Redis（留空则从 JD 中识别）">
        </label>
        <label class="form-field">
          <span>岗位要求</span>
          <textarea class="form-input" id="fReq" rows="3" placeholder="留空则用 JD 正文"></textarea>
        </label>
      </div>

      <div class="form-foot">
        <button class="btn btn-ghost" id="jobCancel" type="button">取消</button>
        <button class="btn btn-primary" id="jobSubmit" type="button">解析并录入</button>
      </div>`;

    openDrawer();
    $('jobCancel').onclick = closeDrawer;
    $('jobSubmit').onclick = submitJob;
    setTimeout(() => $('jdText')?.focus(), 120);
  }

  async function submitJob() {
    const btn = $('jobSubmit');
    const payload = {
      jd_text: $('jdText').value.trim(),
      job_name: $('fJobName').value.trim(),
      salary_text: $('fSalary').value.trim(),
      skills: $('fSkills').value.split(/[、,，;；\s]+/).filter(Boolean),
      requirements: $('fReq').value.trim(),
      status: $('fStatus').value,
    };
    if (!payload.jd_text && !payload.job_name) {
      toast('请粘贴 JD 全文，或至少填写职位名称', 'err'); return;
    }
    if (!payload.jd_text && !payload.skills.length) {
      toast('没有 JD 文本时，请手工填写技能关键词', 'err'); return;
    }

    btn.disabled = true;
    btn.textContent = '解析中…';
    try {
      const data = await api('/job/create', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      toast(`已录入「${data.job.job_name}」`, 'ok');
      await loadStats();
      await loadJobs(true);
      await loadMatches(data.job.id);
      showJobResult(data);
      addMsg('assistant', `已录入职位「${esc(data.job.job_name)}」（${esc(data.job.salary_text || '面议')}），`
        + `识别到技能关键词 ${data.job.skills.length} 项，已对库里 ${data.candidate_count} 份简历算好两维匹配度。`);
    } catch (e) {
      btn.disabled = false;
      btn.textContent = '解析并录入';
      toast('录入失败：' + e.message, 'err');
    }
  }

  function showJobResult(d) {
    const j = d.job;
    const p = d.parsed || {};
    const rows = d.candidates || [];
    $('drawerTitle').textContent = `已录入：${j.job_name}`;
    $('drawerBody').innerHTML = `
      <div class="field-ok"><i>✓</i>${d.updated ? '同名职位已覆盖更新' : '职位已入库'}
        · 技能关键词 ${j.skills.length} 项 · ${d.candidate_count} 份简历已完成两维打分</div>

      <div class="sec">
        <div class="sec-title">职位信息</div>
        <dl class="kv">
          <dt>职位名称</dt><dd>${esc(j.job_name)}</dd>
          <dt>薪资范围</dt><dd>${esc(j.salary_text || '面议')}</dd>
          <dt>状态</dt><dd>${esc(j.status)}</dd>
          <dt>JD 长度</dt><dd>${p.text_length || 0} 字</dd>
        </dl>
      </div>

      <div class="sec">
        <div class="sec-title">技能关键词（技术点匹配依据）</div>
        <div class="pill-list">${(j.skills || []).map((s) => `<span class="pill">${esc(s)}</span>`).join('')
          || '<span style="color:#93a1b5;font-size:12.5px">未识别到</span>'}</div>
        <div class="miss-row">与简历解析共用同一套词表，两边的技能名可直接对齐</div>
      </div>

      <div class="sec">
        <div class="sec-title">岗位要求（项目匹配依据）</div>
        <div class="req-box">${esc(j.requirements || '—')}</div>
      </div>

      <div class="sec">
        <div class="sec-title">该职位下的候选人（前 5）</div>
        ${rows.length ? rows.map((m) => `
          <div class="mini-match">
            <span class="nm">${esc(m.name)} <span style="color:#93a1b5;font-size:11.5px">${m.years ? m.years + '年' : ''} ${esc(m.current_title || '')}</span></span>
            <span class="sc s-${scoreClass(m.total_score)}">${num(m.total_score)}%</span>
            <span></span>
            <span style="font-size:11.5px;color:#5a6a80">技术 ${num(m.tech_score)} · 项目 ${num(m.project_score)}</span>
          </div>`).join('')
        : '<div class="empty"><b>库里还没有简历</b>点右上角「上传简历」，入库后会把这家职位的匹配度一并算好</div>'}
      </div>`;
    openDrawer();
  }

  /* ============================================================ 简历上传 */
  async function uploadFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    for (const f of list) {
      toast(`正在解析「${f.name}」…`);
      const fd = new FormData();
      fd.append('file', f);
      try {
        const data = await api('/resume/upload', { method: 'POST', body: fd });
        toast(`「${data.resume.name}」已入库`, 'ok');
        showUploadResult(data);
        await loadStats();
        await loadJobs(true);
        await loadMatches(data.best_job_id || state.currentJobId);
        addMsg('assistant', `已解析并入库「${esc(data.resume.name)}」：技能 ${data.field_check['技能字段条数']} 项、项目经历 ${data.field_check['项目经历条数']} 段，两维匹配度已算好。要我看看 TA 适合哪些岗位吗？`);
      } catch (e) {
        toast(`上传失败：${e.message}`, 'err');
      }
    }
  }

  function showUploadResult(d) {
    const r = d.resume;
    $('drawerTitle').textContent = `已入库：${r.name}`;
    $('drawerBody').innerHTML = `
      <div class="field-ok"><i>✓</i>解析完成 · 技能与项目经历已分列存储（技能 ${d.field_check['技能字段条数']} 项 / 项目 ${d.field_check['项目经历条数']} 段）</div>

      <div class="sec">
        <div class="sec-title">基本信息</div>
        <dl class="kv">
          <dt>姓名</dt><dd>${esc(r.name)}</dd>
          <dt>年限 / 岗位</dt><dd>${r.years ? r.years + ' 年' : '未识别'} · ${esc(r.current_title || '—')}</dd>
          <dt>学历</dt><dd>${esc(r.education || '—')}</dd>
          <dt>期望薪资</dt><dd>${esc(r.expect_salary || '面议')}</dd>
          <dt>来源文件</dt><dd>${esc(r.source_file)}</dd>
        </dl>
      </div>

      <div class="sec">
        <div class="sec-title">技能（技术点匹配依据）</div>
        <div class="pill-list">${(r.skills || []).map((s) => `<span class="pill">${esc(s)}</span>`).join('') || '<span style="color:#93a1b5;font-size:12.5px">未识别到技能</span>'}</div>
      </div>

      <div class="sec">
        <div class="sec-title">项目经历（项目匹配依据）</div>
        ${(r.projects || []).map((p) => `
          <div class="proj-card">
            <h4>${esc(p.name)}</h4>
            <div class="meta">${esc(p.period || '时间未识别')}</div>
            <div class="pill-list">${(p.tech || []).map((t) => `<span class="pill">${esc(t)}</span>`).join('')}</div>
          </div>`).join('') || '<span style="color:#93a1b5;font-size:12.5px">未识别到项目经历</span>'}
      </div>

      <div class="sec">
        <div class="sec-title">与各职位的两维匹配度</div>
        ${(d.matches || []).map((m) => `
          <div class="mini-match">
            <span class="nm">${esc(m.job_name)} <span style="color:#93a1b5;font-size:11.5px">${esc(m.salary_text)}</span></span>
            <span class="sc s-${scoreClass(m.total_score)}">${num(m.total_score)}%</span>
            <span></span>
            <span style="font-size:11.5px;color:#5a6a80">技术 ${num(m.tech_score)} · 项目 ${num(m.project_score)}</span>
          </div>`).join('')}
      </div>`;
    openDrawer();
  }

  function closeDrawer() {
    $('drawerMask').classList.remove('show');
    $('drawer').classList.remove('show');
  }

  /* ============================================================ 面试安排 */
  async function showInterviews() {
    let data;
    try { data = await api('/interview/list'); } catch (e) { toast(e.message, 'err'); return; }
    $('drawerTitle').textContent = `面试安排（${data.total}）`;
    $('drawerBody').innerHTML = data.total
      ? data.interviews.map((v) => `
        <div class="proj-card">
          <h4>${esc(v.resume_name)} → ${esc(v.job_name)}</h4>
          <div class="meta">${esc(v.interview_time)} · <span class="badge">${esc(v.status)}</span></div>
          <p style="color:#93a1b5;font-size:12px">interview_id = ${v.id} · 创建于 ${esc(v.created_at)}</p>
        </div>`).join('')
      : '<div class="empty"><b>还没有面试安排</b>在对话里说「约张伟面试」即可落库</div>';
    openDrawer();
  }

  /* ============================================================ 事件绑定 */
  function bind() {
    $('composer').addEventListener('submit', (e) => {
      e.preventDefault();
      if (state.busy) { toast('还在处理上一条，请稍候'); return; }
      const v = $('input').value.trim();
      if (!v) return;
      $('input').value = '';
      autosize();
      send(v);
    });

    $('input').addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        $('composer').requestSubmit();
      }
    });
    $('input').addEventListener('input', autosize);

    $('btnNewJob').addEventListener('click', showJobForm);
    $('btnUpload').addEventListener('click', () => $('fileInput').click());
    $('fileInput').addEventListener('change', (e) => {
      uploadFiles(e.target.files);
      e.target.value = '';
    });

    $('btnInterviews').addEventListener('click', showInterviews);
    $('drawerClose').addEventListener('click', closeDrawer);
    $('drawerMask').addEventListener('click', closeDrawer);
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });

    $('btnClearChat').addEventListener('click', () => { welcome(); });
    $('btnReset').addEventListener('click', async () => {
      if (!confirm('确定要把职位与简历重置为内置演示数据吗？上传的简历会被清空。')) return;
      try {
        await api('/db/reset', { method: 'POST' });
        toast('已重置为演示数据', 'ok');
        welcome();
        await loadStats();
        await loadJobs(false);
      } catch (e) { toast(e.message, 'err'); }
    });

    $('quickRow').addEventListener('click', (e) => {
      const chip = e.target.closest('.chip');
      if (chip) send(chip.dataset.q);
    });

    // 拖拽上传
    const stop = (e) => { e.preventDefault(); e.stopPropagation(); };
    ['dragenter', 'dragover', 'dragleave', 'drop'].forEach((n) => {
      document.addEventListener(n, stop, false);
    });
    document.addEventListener('drop', (e) => uploadFiles(e.dataTransfer.files));
  }

  function autosize() {
    const t = $('input');
    t.style.height = 'auto';
    t.style.height = Math.min(120, t.scrollHeight) + 'px';
  }

  /* ============================================================ 启动 */
  async function boot() {
    bind();
    welcome();
    await loadStats();
    try {
      await loadJobs(false);
    } catch (e) {
      $('jobsList').innerHTML = `<div class="empty"><b>无法连接后端</b>${esc(e.message)}</div>`;
      toast('后端未就绪：' + e.message, 'err');
    }
  }

  boot();
})();
