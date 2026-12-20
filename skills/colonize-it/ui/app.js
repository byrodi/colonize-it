import {battleMap} from './battlemap.js';
import {setArmy, renderTierBadge} from './sprites.js';
// Colonize It! UI — Ant Colony Design + Live Backend + Per-Pipeline Relay.
// Zero external dependencies; connects to colonize_core HTTP REST + SSE APIs.

import {
  renderSideAntSVG,
  renderAvatarTile,
  renderAntPill,
} from './sprites.js';

import { buildRadar } from './graph.js';

// === APPLICATION STATE ===
const state = {
  activeTab: 'overview',
  sseConnected: false,
  sseSource: null,
  sseRetryTimer: null,
  loading: true,

  // Live backend snapshot from GET /api/state
  status: {
    title: 'Colonize It!',
    workspace: '',
    head_seq: 0,
    captured: false,
    open_comms: '',
    sectors: [{ name: 'main', topic: 'Default sector', creator: 'general', archived: false, subscribers: [] }],
    members: [],
  },
  plan: { goal: { title: '', line: '' }, tasks: {}, sectors: [] },
  posts: [],
  models: [],
  lastSeenHeadSeq: 0,

  // Overview interactive filters & accordions
  overviewTeamFilter: 'all',
  overviewProgressExpanded: false,
  overviewExpandedSectors: {},

  // Board filters & composer
  commsSearch: '',
  commsSector: '*', // '*' | 'main' | area sector
  commsMember: 'all',
  commsFrom: 'all',
  commsTo: 'all',
  commsSelectedSenders: [], // [] = all senders visible
  commsOpenDropdown: null, // 'from' | 'to' | null
  commsFollow: true,
  commsFiltersOpen: false,
  selectedCommsSeq: null,
  highlightedCommsSeq: null,
  composerSector: 'main',
  composerSender: 'general',
  composerText: '',
  mentionPopupIndex: 0,
  mentionPopupItems: [],
  mentionRange: null,

  // Members tab
  memberSearch: '',
  retiredExpanded: false,

  // Transient antenna @mention signals: { [memberName]: 'send' }
  activeSignals: {},
  signalClearTimer: null,

  // Graph tab
  graphSeq: 0,
  graphFollowLive: true,
  graphMode: 'radar',
  graphHideInactive: false,
  graphPlaying: false,
  graphPlayTimer: null,

  // Pipelines tab (live per-pipeline food-handoff relay)
  pipelineId: null,
  pipelineStepIdx: 0,
  pipelinePlaying: false,
  pipelinePlayTimer: null,
  pipelineAnimating: false,
  pipelineCarrier: null,
  pipelineHolder: null,
  pipelineFood: 'task',
  pipelineSparkAt: null,
  pipelineAnimTimers: [],
  pipelineFollowLive: true,

  activeModal: null,
};

// === UTILITIES ===
function escapeHtml(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function getMember(name) {
  return state.status.members.find((m) => m.name === name) || null;
}

function getActiveMembers() {
  return state.status.members.filter((m) => m.state !== 'retired');
}

function getWorkspaceLabel(pathStr) {
  if (!pathStr) return 'workspace';
  const normalized = String(pathStr).replaceAll('\\', '/').replace(/\/+$/, '');
  const parts = normalized.split('/').filter(Boolean);
  if (parts.length <= 2) return normalized;
  return parts.slice(-2).join('/');
}

function formatClock(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 19) || '';
  return d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function formatShortTime(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso).slice(11, 16) || '';
  return d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit' });
}

function elapsedSecondsBetween(firstIso, curIso) {
  if (!firstIso || !curIso) return 0;
  const a = new Date(firstIso).getTime();
  const b = new Date(curIso).getTime();
  if (Number.isNaN(a) || Number.isNaN(b)) return 0;
  return Math.max(0, Math.round((b - a) / 1000));
}

function classifyPostKind(post) {
  if (!post) return 'chat';
  if (post.is_stall) return 'stall';
  const text = String(post.text || '');
  const lower = text.toLowerCase();
  if (post.is_captured) return 'captured';
  if (post.sender === 'general' && (post.mentions || []).length > 0) {
    return 'dispatch';
  }
  if (/^\s*(?:@[a-z0-9_-]+\s+)*\[?bug\]?/i.test(text) || /\b(bug found|fail(?:ed|ing|ure)?|broken|error:|regression|mismatch)\b/.test(lower)) {
    return 'bug';
  }
  if (/\b(fix(?:ed|ing)?|patch(?:ed)?|resolved)\b/.test(lower)) {
    return 'fix';
  }
  if (/\[ready\]/.test(lower) || /\b(ready for review|please verify|check diffs)\b/.test(lower)) {
    return 'handoff';
  }
  return 'chat';
}

function extractFirstCodeBlock(text) {
  const m = String(text || '').match(/```[\w-]*\n([\s\S]*?)```/);
  if (m && m[1].trim()) return m[1].trim();
  return '';
}

function formatInlineTokens(rawText) {
  let html = escapeHtml(rawText);
  // Inline code spans first via placeholders so mentions/seq inside backticks stay plain code
  const codeSlots = [];
  html = html.replace(/`([^`]+)`/g, (_m, code) => {
    const idx = codeSlots.length;
    codeSlots.push(`<code>${code}</code>`);
    return `\u0000CODE${idx}\u0000`;
  });

  // Sector mentions @#sector
  html = html.replace(/@#([a-z0-9][a-z0-9_-]*)/gi, (_m, ch) => {
    return `<span class="mention-chip is-sector" data-filter-sector="${ch}">@#${ch}</span>`;
  });

  // Member mentions @name
  html = html.replace(/(^|[\s([{"'])@([a-z0-9][a-z0-9_-]*)/gi, (m, lead, name) => {
    const lower = name.toLowerCase();
    const exists = lower === 'all' || Boolean(getMember(lower));
    if (!exists) return m;
    return `${lead}<span class="mention-chip" data-filter-to="${lower === 'all' ? '@all' : lower}" title="Show posts to @${lower}">@${name}</span>`;
  });

  // Post sequence links #4
  html = html.replace(/(^|[\s([{"'])#(\d+)\b/g, (_m, lead, seqStr) => {
    return `${lead}<a class="seq-link" data-jump-seq="${seqStr}">#${seqStr}</a>`;
  });

  // Bold **text** and italic *text*
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/(^|[^*])\*([^*\n]+)\*/g, '$1<em>$2</em>');

  html = html.replace(/\u0000CODE(\d+)\u0000/g, (_m, idx) => codeSlots[Number(idx)] || '');
  return html;
}

function formatMarkdownBody(rawText) {
  const cleaned = String(rawText || '').trim();
  if (!cleaned) return '';
  const blocks = [];
  const fenceRe = /```([\w-]*)\n?([\s\S]*?)```/g;
  let lastIdx = 0;
  let match;
  while ((match = fenceRe.exec(cleaned)) !== null) {
    const before = cleaned.slice(lastIdx, match.index);
    if (before.trim()) blocks.push({ type: 'text', value: before });
    blocks.push({ type: 'code', lang: match[1] || '', value: match[2].replace(/\n$/, '') });
    lastIdx = fenceRe.lastIndex;
  }
  const tail = cleaned.slice(lastIdx);
  if (tail.trim()) blocks.push({ type: 'text', value: tail });

  return blocks.map((b) => {
    if (b.type === 'code') {
      return `<pre><code>${escapeHtml(b.value)}</code></pre>`;
    }
    const lines = b.value.split(/\r?\n/);
    let html = '';
    let listType = null;
    const closeList = () => {
      if (listType) {
        html += `</${listType}>`;
        listType = null;
      }
    };
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) {
        closeList();
        continue;
      }
      const ulMatch = rawLine.match(/^\s*[-*•]\s+(.+)$/);
      const olMatch = rawLine.match(/^\s*\d+[.)]\s+(.+)$/);
      if (ulMatch) {
        if (listType !== 'ul') { closeList(); html += '<ul>'; listType = 'ul'; }
        html += `<li>${formatInlineTokens(ulMatch[1])}</li>`;
      } else if (olMatch) {
        if (listType !== 'ol') { closeList(); html += '<ol>'; listType = 'ol'; }
        html += `<li>${formatInlineTokens(olMatch[1])}</li>`;
      } else {
        closeList();
        html += `<p>${formatInlineTokens(rawLine)}</p>`;
      }
    }
    closeList();
    return html;
  }).join('');
}

function describeMemberVisualStatus(member, antState, { isSending = false, isCaptured = false } = {}) {
  if (isSending) return { icon: '📡', label: 'Sending msg', tone: 'send' };
  if (!member || antState === 'retired' || member.state === 'retired') {
    return { icon: '✕', label: 'Retired', tone: 'muted' };
  }
  if (member.error) {
    return { icon: '⚠', label: 'Paused / err', tone: 'muted' };
  }
  if (isCaptured) return { icon: '✓', label: 'Captured', tone: 'captured' };
  if (antState === 'deployed') {
    const raw = String(member.last_snippet || '').trim();
    const lower = raw.toLowerCase();
    if (/edit|write|implement|patch/.test(lower)) return { icon: '✎', label: 'Editing code', tone: 'deployed' };
    if (/read|inspect|search|check/.test(lower)) return { icon: '🔍', label: 'Reading files', tone: 'deployed' };
    if (/test|pytest|unittest|run\b/.test(lower)) return { icon: '>_', label: 'Running tests', tone: 'deployed' };
    if (/fix/.test(lower)) return { icon: '🔧', label: 'Fixing bug', tone: 'deployed' };
    return { icon: '⚙', label: 'Deployed', tone: 'deployed' };
  }
  return { icon: '💤', label: 'Standby', tone: 'sleep' };
}

let toastTimer = null;
function showToast(msg, isError = false) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.style.borderColor = isError ? 'rgba(244,63,94,0.6)' : '';
  el.style.color = isError ? '#fda4af' : '';
  el.classList.add('is-open');
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('is-open'), isError ? 3400 : 2200);
}

function triggerAntennaSignal(fromId, durationMs = 1700) {
  if (state.signalClearTimer) clearTimeout(state.signalClearTimer);
  state.activeSignals = {};
  if (fromId) state.activeSignals[fromId] = 'send';
  syncHeader();
  renderActiveTab();
  state.signalClearTimer = setTimeout(() => {
    state.activeSignals = {};
    syncHeader();
    renderActiveTab();
  }, durationMs);
}

// === API HELPERS (read-only UI) ===
async function apiGet(url) {
  const resp = await fetch(url, { cache: 'no-store' });
  const data = await resp.json();
  if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
  return data;
}

async function refreshState({ isSseUpdate = false } = {}) {
  try {
    const prevHead = state.status.head_seq || 0;
    const data = await apiGet('/api/state');
    const prevPostsLen = state.posts.length;

    state.status = data.status || state.status;
    setArmy(state.status.members);
    state.plan = data.plan || { goal: { title: '', line: '' }, tasks: {}, sectors: [] };
    state.posts = Array.isArray(data.posts) ? data.posts : [];
    state.models = Array.isArray(data.models) ? data.models : [];
    state.loading = false;

    const newHead = state.status.head_seq || state.posts.length;
    if (state.graphFollowLive || state.graphSeq === 0 || state.graphSeq > state.posts.length) {
      state.graphSeq = state.posts.length;
    }

    const pipelines = derivePipelines();
    if (!state.pipelineId || !pipelines.some((p) => p.id === state.pipelineId)) {
      state.pipelineId = pipelines[0]?.id || null;
      stopPipelinePlay();
      state.pipelineFollowLive = true;
      resetPipelinePoseToStep(Infinity, pipelines);
    }

    syncHeader();
    const incoming = isSseUpdate && newHead > prevHead && state.posts.length > prevPostsLen;
    const pipe = getActivePipeline(pipelines);
    const latestStep = pipe?.steps.at(-1);
    if (state.pipelineFollowLive && latestStep && latestStep.postSeq > prevHead) {
      if (incoming && state.activeTab === 'pipelines') {
        playPipelineStepTransition(latestStep.index);
        return;
      }
      resetPipelinePoseToStep(latestStep.index, pipelines);
    }

    if (incoming && state.activeTab !== 'pipelines') {
      const anchor = state.activeTab === 'comms' && !state.commsFollow && window.scrollY > 0
        ? document.querySelector('#comms-feed .comms-post') : null;
      const previousTop = anchor?.getBoundingClientRect().top;
      triggerAntennaSignal(state.posts.at(-1).sender, 1900);
      if (anchor) {
        const current = document.getElementById(anchor.id);
        if (current) window.scrollBy(0, current.getBoundingClientRect().top - previousTop);
      }
      if (state.activeTab === 'comms' && state.commsFollow) {
        const latest = document.querySelector('#comms-feed .comms-post');
        if (Number(latest?.dataset.postSeq) > prevHead) {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      }
    } else if (state.activeTab !== 'pipelines' || !state.pipelineAnimating) {
      renderActiveTab();
    }
  } catch (err) {
    state.loading = false;
    showToast(`Failed to load state: ${err.message}`, true);
  }
}

function connectSSE() {
  if (state.sseSource) {
    state.sseSource.close();
    state.sseSource = null;
  }
  const src = new EventSource('/api/events');
  state.sseSource = src;

  src.addEventListener('open', () => {
    state.sseConnected = true;
    syncHeader();
  });

  src.addEventListener('update', () => {
    state.sseConnected = true;
    refreshState({ isSseUpdate: true });
  });

  src.addEventListener('error', () => {
    state.sseConnected = false;
    syncHeader();
  });
}

function taskStatus(name) {
  const unit = getMember(name);
  if (unit?.state === 'deployed') return 'Deployed';
  const post = state.posts.findLast(p =>
    (p.sender === name && (p.is_stall || p.is_captured)) ||
    (p.mentions?.includes(name) && p.sender !== name && !p.is_captured));
  // A report can land before CLI teardown times out. Keep the error in Units.
  if (post?.is_captured && post.seq > (unit?.cursor ?? 0)) return 'Captured';
  if (unit?.error || unit?.state === 'halted' || post?.is_stall) return 'Stalled';
  if (post?.is_captured) return 'Captured';
  return unit?.session_id || state.posts.some(p => p.sender === name) ? 'Explored' : 'Fog';
}

function deriveSectors() {
  const members = state.status.members || [];
  let rawSectors = Array.isArray(state.plan.sectors) ? state.plan.sectors : [];
  const pipelines = derivePipelines();
  if (!rawSectors.length) {
    const groups = new Map();
    for (const m of members) {
      if (['general','radar','chronicle'].includes(m.role) || m.state==='retired') continue;
      const names = m.sectors.filter(c=>c!=='main');
      for (const id of names.length ? names : [m.name]) {
        if (!groups.has(id)) groups.set(id,{id,title:id,tasks:[]});
        groups.get(id).tasks.push(m.name);
      }
    }
    rawSectors = [...groups.values()];
  }
  return rawSectors.map((t) => {
      const taskNames = Array.isArray(t.tasks) ? t.tasks : [];
      const flags = taskNames.map(taskStatus);
      const capturedCount = flags.filter(f=>f==='Captured').length;
      const totalCount = Math.max(1,taskNames.length);
      const status = flags.includes('Stalled') ? 'Stalled' : capturedCount===totalCount ? 'Captured'
        : flags.includes('Deployed') || capturedCount ? 'Deployed' : flags.includes('Explored') ? 'Explored' : 'Fog';

      let nowText = '';
      for (let i = state.posts.length - 1; i >= 0; i--) {
        const p = state.posts[i];
        if (taskNames.includes(p.sender) || (p.mentions || []).some((x) => taskNames.includes(x))) {
          const clean = String(p.text || '').trim().replace(/\s+/g, ' ').slice(0, 72);
          nowText = `#${p.seq} @${p.sender}: ${clean}`;
          break;
        }
      }

      const linkedPipe = pipelines.find((pl) => pl.id === `sector:${t.id}`) ||
        pipelines.find((pl) => taskNames.some((n) => pl.stations.includes(n))) ||
        pipelines[0];

      return {
        id: t.id || `sector-${t.title}`,
        title: t.title || 'Sector',
        goal: t.goal || '',
        taskNames,
        capturedCount,
        totalCount,
        status,
        nowText,
        pipelineId: linkedPipe ? linkedPipe.id : null,
      };
    });
  }

function buildStepsFromPosts(postsList, stations, fallbackDetail = '') {
  const stationSet = new Set(stations);
  const nonCoordSet = new Set(stations.filter((s) => s !== 'general'));
  const steps = [];

  for (const p of postsList) {
    if (p.direct_to) continue;
    const mentions = (p.mentions || []).filter((m) => m !== 'all' && m !== p.sender);
    const touchesSoldier = nonCoordSet.size > 0
      ? (nonCoordSet.has(p.sender) || mentions.some((m) => nonCoordSet.has(m)))
      : (stationSet.has(p.sender) || mentions.some((m) => stationSet.has(m)));
    if (!touchesSoldier) continue;

    let from = stationSet.has(p.sender) ? p.sender : stations[0];
    let to = mentions.find((m) => stationSet.has(m) && m !== from) ||
      (mentions.length && stationSet.has(mentions[0]) ? mentions[0] : null);

    if (!to) {
      if (p.is_captured && stationSet.has('general') && from !== 'general') {
        to = 'general';
      } else {
        const alt = stations.find((s) => s !== from);
        if (!alt) continue;
        to = alt;
      }
    }

    const kind = classifyPostKind(p);
    let foodType = 'task';
    if (kind === 'bug' || kind === 'stall') foodType = 'bug';
    else if (kind === 'captured' && (p.sender === 'inspector' || to === 'general' || from === 'inspector')) foodType = 'captured';
    else if (kind === 'captured' || kind === 'handoff' || kind === 'fix') foodType = 'review';
    else if (kind === 'dispatch') foodType = 'task';
    else foodType = from === 'general' ? 'task' : 'review';

    const cleanBody = String(p.text || '').trim();
    const shortTitle =
      kind === 'dispatch' ? `General briefs @${to}`
        : kind === 'bug' ? `@${from} reports issue → @${to}`
          : kind === 'stall' ? `Stall alert → @${to}`
            : kind === 'fix' ? `@${from} sends fix → @${to}`
              : (foodType === 'captured' ? `@${from} verified [captured] → @${to}`
                : kind === 'captured' ? `@${from} ready for review → @${to}`
                  : `@${from} → @${to}`);

    const chipWord =
      kind === 'dispatch' ? 'Brief'
        : kind === 'bug' ? 'Bug!'
          : kind === 'stall' ? 'Stall'
            : kind === 'fix' ? 'Fix'
              : foodType === 'captured' ? 'Verified [captured]'
                : kind === 'captured' ? 'Ready [captured]'
                  : 'Update';

    const codeBlock = extractFirstCodeBlock(cleanBody);
    const output = codeBlock || `#${p.seq} · #${p.sector || 'main'} · ${formatClock(p.ts)} · ${from} → ${to}`;

    steps.push({
      index: steps.length,
      label: `${steps.length + 1}. ${chipWord}`,
      from,
      to,
      foodType,
      kind,
      postSeq: p.seq,
      ts: p.ts,
      sector: p.sector || 'main',
      title: shortTitle,
      detail: cleanBody || fallbackDetail,
      output,
    });
  }

  return steps;
}

function derivePipelines() {
  const members = state.status.members || [];
  const memberNames = new Set(members.map((m) => m.name));
  const inspectors = members.filter((m) => m.role === 'inspector' && m.state !== 'retired').map((m) => m.name);
  const nonSysSoldiers = members
    .filter((m) => m.role !== 'general' && m.role !== 'radar' && m.role !== 'chronicle' && m.state !== 'retired')
    .map((m) => m.name);
  const result = [];

  // 1) Explicit plan.pipelines if provided
  if (Array.isArray(state.plan.pipelines) && state.plan.pipelines.length > 0) {
    for (const pl of state.plan.pipelines) {
      const stations = (pl.stations || []).filter((n) => memberNames.has(n));
      if (stations.length < 2) continue;
      const steps = Array.isArray(pl.steps) && pl.steps.length
        ? pl.steps.map((s, idx) => ({ ...s, index: idx }))
        : buildStepsFromPosts(state.posts, stations, pl.subtitle || '');
      result.push({
        id: `custom:${pl.id || pl.title}`,
        title: pl.title || 'Pipeline',
        subtitle: pl.subtitle || '',
        stations,
        steps,
        source: 'plan',
      });
    }
    return result;
  }

  const coveredSoldiers = new Set();

  // 2) Per-sector pipelines from plan.sectors
  if (Array.isArray(state.plan.sectors)) {
    for (const th of state.plan.sectors) {
      const taskMembers = (th.tasks || []).filter((n) => memberNames.has(n));
      if (!taskMembers.length) continue;
      taskMembers.forEach((n) => coveredSoldiers.add(n));
      const stations = ['general', ...taskMembers];
      for (const v of inspectors) {
        if (!stations.includes(v)) stations.push(v);
      }
      const uniqueStations = Array.from(new Set(stations.filter((n) => memberNames.has(n))));
      const steps = buildStepsFromPosts(state.posts, uniqueStations, th.goal || '');
      if (uniqueStations.length >= 2) {
        result.push({
          id: `sector:${th.id || th.title}`,
          title: th.title || 'Sector',
          subtitle: th.goal || '',
          stations: uniqueStations,
          steps,
          source: 'sector',
        });
      }

      // Also expose individual per-soldier pipeline whenever a sector has 2+ soldiers
      // so the user can inspect every single track separately!
      if (taskMembers.length >= 2) {
        for (const wName of taskMembers) {
          const wStations = Array.from(new Set(['general', wName, ...inspectors].filter((n) => memberNames.has(n))));
          const wPosts = state.posts.filter((p) =>
            p.sender === wName ||
            (p.mentions || []).includes(wName) ||
            (p.sender === 'inspector' && p.is_captured && wStations.includes(p.sender))
          );
          const wSteps = buildStepsFromPosts(wPosts, wStations, state.plan.tasks?.[wName] || '');
          if (wStations.length >= 2) {
            result.push({
              id: `soldier:${wName}`,
              title: `@${wName}`,
              subtitle: state.plan.tasks?.[wName] || `Individual track for @${wName}`,
              stations: wStations,
              steps: wSteps,
              source: 'soldier',
            });
          }
        }
      }
    }
  }

  // 3) Individual pipelines for any soldier not covered by plan.sectors
  for (const wName of nonSysSoldiers) {
    if (coveredSoldiers.has(wName)) continue;
    const wStations = Array.from(new Set(['general', wName, ...inspectors].filter((n) => memberNames.has(n))));
    const wPosts = state.posts.filter((p) => p.sender === wName || (p.mentions || []).includes(wName));
    const wSteps = buildStepsFromPosts(wPosts, wStations, state.plan.tasks?.[wName] || '');
    if (wStations.length >= 2) {
      result.push({
        id: `soldier:${wName}`,
        title: `@${wName}`,
        subtitle: state.plan.tasks?.[wName] || `Track for @${wName}`,
        stations: wStations,
        steps: wSteps,
        source: 'soldier',
      });
    }
  }

  // 4) Area sector pipelines only when no plan sectors or soldier tracks exist
  if (!result.length) {
    const areaSectors = (state.status.sectors || []).filter((c) => c.name !== 'main');
    for (const ch of areaSectors) {
      const chPosts = state.posts.filter((p) => p.sector === ch.name);
      if (!chPosts.length) continue;
      const actors = new Set(['general']);
      chPosts.forEach((p) => {
        if (memberNames.has(p.sender)) actors.add(p.sender);
        (p.mentions || []).forEach((m) => { if (memberNames.has(m)) actors.add(m); });
      });
      const stations = Array.from(actors);
      if (stations.length < 2) continue;
      const steps = buildStepsFromPosts(chPosts, stations, ch.topic || '');
      if (steps.length) {
        result.push({
          id: `sector:${ch.name}`,
          title: `#${ch.name}`,
          subtitle: ch.topic || `Sector activity in #${ch.name}`,
          stations,
          steps,
          source: 'sector',
        });
      }
    }
  }

  // Fallback if brand new empty colonize
  if (!result.length && members.length >= 1) {
    const stations = members.slice(0, 4).map((m) => m.name);
    result.push({
      id: 'default',
      title: 'Main Relay',
      subtitle: 'Standby for colonize briefs and handoffs',
      stations,
      steps: buildStepsFromPosts(state.posts, stations, ''),
      source: 'default',
    });
  }

  return result;
}

// === HEADER & TAB NAVIGATION ===
function syncHeader() {
  const titleEl = document.getElementById('colonize-title');
  if (titleEl) titleEl.textContent = state.status.title || 'Colonize It!';
  const titleIconEl = document.getElementById('colonize-title-icon');
  if (titleIconEl) {
    titleIconEl.innerHTML = renderSideAntSVG('general', { role: 'general', antennaSignal: state.activeSignals.general, state: 'idle', width: 32, height: 24, showZ: false });
  }

  const members = state.status.members || [];
  const activeCount = members.filter((m) => m.state === 'deployed').length;

  document.getElementById('tab-comms-count').textContent = String(state.posts.length);
  document.getElementById('tab-members-count').textContent = String(members.length);
  document.getElementById('tab-pipelines-count').textContent = String(derivePipelines().length);

  const badge = document.getElementById('live-badge');
  badge.classList.remove('is-paused', 'is-warn', 'is-captured');
  if (!state.sseConnected) {
    badge.classList.add('is-warn');
    badge.innerHTML = '<span class="dot"></span>Reconnecting';
  } else if ((state.activeTab === 'graph' && !state.graphFollowLive && state.graphSeq < state.posts.length) ||
             (state.activeTab === 'pipelines' && !state.pipelineFollowLive)) {
    badge.classList.add('is-paused');
    badge.innerHTML = '<span class="dot"></span>Replay';
  } else if (state.status.captured && activeCount === 0) {
    badge.classList.add('is-captured');
    badge.innerHTML = '<span class="dot"></span>Captured';
  } else {
    badge.innerHTML = '<span class="dot"></span>Live';
  }
}

// === CROSS-TAB BOARD FILTERS ===
// Clicking a member, recipient, @mention or #sector applies the matching Board filter;
// clicking an ant in Pipelines/Graph opens that member's Overview slice.
const COMMS_FILTER_SELECTOR = '[data-filter-from], [data-filter-to], [data-filter-sector], [data-overview-member]';

function renderRecipientHandles(mentions) {
  return (mentions || []).map((r) => {
    const value = r === 'all' ? '@all' : r;
    return `<span class="recipient-handle" data-filter-to="${escapeHtml(value)}">@${escapeHtml(r)}</span>`;
  }).join(' ');
}

function applyCommsFilter({ from, to, sector }) {
  const onComms = state.activeTab === 'comms';
  if (!onComms) {
    // Arriving from another tab: start from a clean Board so the filter is the only one active.
    state.commsSearch = '';
    state.commsFrom = 'all';
    state.commsTo = 'all';
    state.commsSector = '*';
  }
  state.commsSelectedSenders = [];
  state.commsMember = 'all';
  state.commsOpenDropdown = null;
  // Within Board, clicking the currently active value toggles that filter off.
  if (from !== undefined) state.commsFrom = onComms && state.commsFrom === from ? 'all' : from;
  if (to !== undefined) state.commsTo = onComms && state.commsTo === to ? 'all' : to;
  if (sector !== undefined) state.commsSector = onComms && state.commsSector === sector ? '*' : sector;
  state.commsFiltersOpen = true;
  if (onComms) renderComms();
  else switchTab('comms');
  window.scrollTo({ top: 0 });
}

function openOverviewForMember(name) {
  // Soldiers get their own Overview slice; the general owns the whole colonize, so show everything.
  const isSoldier = (state.status.members || []).some((m) => m.name === name && m.role !== 'general');
  state.zone = null;
  state.overviewTeamFilter = isSoldier ? name : 'all';
  if (state.activeTab === 'overview') renderOverview();
  else switchTab('overview');
  window.scrollTo({ top: 0 });
}

function handleCommsFilterClick(e) {
  const el = e.target.closest(COMMS_FILTER_SELECTOR);
  if (!el) return;
  e.preventDefault();
  e.stopPropagation();
  if (el.dataset.overviewMember) openOverviewForMember(el.dataset.overviewMember);
  else if (el.dataset.filterFrom) applyCommsFilter({ from: el.dataset.filterFrom });
  else if (el.dataset.filterTo) applyCommsFilter({ to: el.dataset.filterTo });
  else if (el.dataset.filterSector) applyCommsFilter({ sector: el.dataset.filterSector });
}

function switchTab(tab) {
  state.activeTab = tab;
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.tab === tab);
  });
  document.querySelectorAll('.tab-panel').forEach((panel) => {
    panel.classList.toggle('is-active', panel.id === `panel-${tab}`);
  });
  if (tab !== 'graph') stopGraphPlay();
  else graphNeedsCenter = true;
  if (tab !== 'pipelines') stopPipelinePlay();
  syncHeader();
  renderActiveTab();
}

// === RENDER: OVERVIEW ===
function isMemberInReview(name) {
  const m = getMember(name);
  if (!m || m.state === 'retired') return false;
  const lastByMember = [...state.posts].reverse().find((p) => p.sender === name);
  if (!lastByMember || lastByMember.is_captured) return false;
  return /\[ready\]/i.test(lastByMember.text || '') && (lastByMember.mentions || []).includes('inspector');
}

function renderOverview() {
  const panel = document.getElementById('panel-overview');
  const oldMap = panel.querySelector('.map-viewport');
  const mapX = oldMap?.scrollLeft || 0;
  const mapY = oldMap?.scrollTop || 0;
  const members = state.status.members || [];
  const teamFilter = state.overviewTeamFilter || 'all';
  const deployedMembers = members.filter((m) => m.state === 'deployed' && (teamFilter === 'all' || m.name === teamFilter));
  const allSectors = deriveSectors();
  const sectors = state.zone ? allSectors.filter(t=>t.id===state.zone) : teamFilter === 'all'
    ? allSectors
    : allSectors.filter((t) => t.taskNames.includes(teamFilter));
  const capturedTasks = sectors.reduce((acc, t) => acc + t.capturedCount, 0);
  const totalTasks = sectors.reduce((acc, t) => acc + t.totalCount, 0);
  const openSectors = sectors.filter((t) => t.capturedCount < t.totalCount).length;
  const inReviewCount = sectors.reduce((acc, t) => acc + t.taskNames.filter((n) => isMemberInReview(n)).length, 0);
  const coord = getMember('general') || { name: 'general', role: 'general', state: 'standby', last_snippet: 'Coordinates soldiers and reviews results.' };
  const teamMembers = members.filter((m) => m.name !== 'general');
  const trioIds = teamMembers.filter((m) => m.state !== 'retired').slice(0, 3).map((m) => m.name);

  // Real circular SVG progress ring arc
  const ringR = 7;
  const ringC = 2 * Math.PI * ringR;
  const ringRatio = totalTasks > 0 ? capturedTasks / totalTasks : 0;
  const ringOffset = ringC * (1 - ringRatio);

  const runningRows = deployedMembers.length
    ? deployedMembers.map((m) => {
        const taskDesc = state.plan.tasks?.[m.name] || `${m.role} · ${m.backend}:${m.model}`;
        const snippet = m.last_snippet || 'Deployed';
        const inReview = isMemberInReview(m.name);
        return `<div class="running-row" data-filter-from="${escapeHtml(m.name)}">
          <div class="running-row-left">
            <span class="spinner"></span>
            <div>
              <div class="running-task-title">${escapeHtml(taskDesc)}</div>
              <div class="running-task-sub"><span class="verb">${escapeHtml(m.backend)}:${escapeHtml(m.model)}</span> · ${escapeHtml(snippet)}</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;flex-shrink:0;">
            ${inReview ? '<span class="in-review-pill">In review</span>' : ''}
            ${renderAntPill(m.name, 'deployed', m.role)}
          </div>
        </div>`;
      }).join('')
    : `<div class="running-row"><span style="color:var(--text-dim);">${teamFilter === 'all' ? 'All soldiers standing by.' : `@${escapeHtml(teamFilter)} standing by.`}</span></div>`;

  const checklistHtml = state.overviewProgressExpanded ? `
    <div class="card progress-checklist">
      ${sectors.flatMap((t) => t.taskNames.map((n) => {
        const status = taskStatus(n);
        const captured = status === 'Captured';
        const desc = state.plan.tasks?.[n] || t.title;
        return `<div class="progress-check-row" data-filter-from="${escapeHtml(n)}">
          <span>${captured ? '<span style="color:var(--green);margin-right:6px;">✓</span>' : '<span style="color:var(--text-muted);margin-right:6px;">○</span>'}<strong>@${escapeHtml(n)}</strong> — ${escapeHtml(desc)}</span>
          <span style="font-family:var(--mono);font-size:11px;color:${captured ? '#86efac' : 'var(--text-muted)'};">${status.toLowerCase()}</span>
        </div>`;
      })).join('')}
    </div>
  ` : '';

  const sectorsHtml = sectors.length
    ? sectors.map((t) => {
        const pct = Math.round((t.capturedCount / Math.max(1, t.totalCount)) * 100);
        const dotCls = t.capturedCount >= t.totalCount ? 'status-dot-green' : t.status === 'Deployed' ? 'status-dot-blue' : 'status-dot-gray';
        const fillCls = t.capturedCount >= t.totalCount ? 'mini-progress-fill is-captured' : 'mini-progress-fill';
        const expanded = Boolean(state.overviewExpandedSectors[t.id]);
        const expandedHtml = expanded ? `
          <div class="sector-expanded-soldiers">
            ${t.taskNames.map((n) => {
              const m = getMember(n);
              return `<span class="ctrl-btn" data-filter-from="${escapeHtml(n)}" style="padding:3px 9px;font-size:12px;">
                ${renderSideAntSVG(n, { state: m?.state === 'retired' ? 'retired' : m?.state === 'deployed' ? 'deployed' : 'idle', role: m?.role || '', width: 20, height: 15, showZ: false })}
                <span>@${escapeHtml(n)}</span>
              </span>`;
            }).join('')}
          </div>
        ` : '';
        return `<div class="card sector-card" data-toggle-sector="${escapeHtml(t.id)}">
          <div class="sector-top">
            <div class="sector-title-group">
              <span class="${dotCls}"></span>
              <span class="sector-title">${escapeHtml(t.title)}</span>
              <span class="sector-status">${escapeHtml(t.status)}</span>
            </div>
            <div class="sector-right">
              <div class="mini-progress-track"><div class="${fillCls}" style="width:${Math.max(pct, t.status === 'Deployed' ? 45 : 0)}%;"></div></div>
              <span style="font-family:var(--mono);font-size:12px;color:var(--text-dim);">${t.capturedCount}/${t.totalCount}</span>
              <svg class="ui-chevron ${expanded ? 'is-expanded' : ''}" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 3.5 4.5 4.5L6 12.5"/></svg>
            </div>
          </div>
          <p class="sector-desc">${escapeHtml(t.goal || t.taskNames.map((n) => `@${n}`).join(', '))}</p>
          <div class="sector-footer">
            <div class="sector-now">${t.nowText ? `<strong>Now</strong> ${escapeHtml(t.nowText)}` : '<span style="color:var(--text-muted);">Standing by</span>'}</div>
            ${t.pipelineId ? `<button type="button" class="pipeline-link-btn" data-open-pipeline="${escapeHtml(t.pipelineId)}">Pipeline →</button>` : ''}
          </div>
          ${expandedHtml}
        </div>`;
      }).join('')
    : '<div class="card" style="padding:14px 16px;color:var(--text-dim);">No sectors for this filter. Click <strong>All</strong> below.</div>';

  const teamTilesHtml = `
    <button type="button" class="team-tile-btn" data-filter-team="all" title="Show all team sectors">
      ${renderAvatarTile('all', { size: 46, selected: teamFilter === 'all', isAll: true, trioIds })}
      <span>All</span>
    </button>
    ${teamMembers.map((m) => `
      <button type="button" class="team-tile-btn" data-filter-team="${escapeHtml(m.name)}" title="Filter Overview to @${escapeHtml(m.name)}">
        ${renderAvatarTile(m.name, { size: 46, selected: teamFilter === m.name, state: m.state, role: m.role, antennaSignal: state.activeSignals[m.name] || null })}
        <span>@${escapeHtml(m.name)}</span>
      </button>
    `).join('')}
  `;

  const goalTitle = state.plan.goal?.title || state.status.title || 'Colonize Goal';
  const goalLine = state.plan.goal?.line || 'Coordinate soldiers and track live progress.';

  panel.innerHTML = `
    <div class="card goal-card">
      <div style="min-width:0;flex:1;">
        <div class="goal-kicker">GOAL</div>
        <h2 class="goal-title">${escapeHtml(goalTitle)}</h2>
        <p class="goal-line">${escapeHtml(goalLine)}</p>
      </div>
    </div>

    ${battleMap(allSectors, members, state.posts, escapeHtml, state.activeSignals, state.zone)}
    <div class="card running-card">
      <div class="running-head">
        <span class="status-dot-blue"></span>
        <span>Deployed</span>
        <span class="running-count">${deployedMembers.length}</span>
      </div>
      ${runningRows}
    </div>

    <div class="card progress-bar-card" id="toggle-progress-btn" style="${state.overviewProgressExpanded ? 'border-bottom-left-radius:0;border-bottom-right-radius:0;margin-bottom:16px;' : ''}">
      <div class="progress-left">
        <svg class="progress-ring-svg" viewBox="0 0 18 18">
          <circle class="ring-bg" cx="9" cy="9" r="${ringR}"></circle>
          <circle class="ring-fg" cx="9" cy="9" r="${ringR}" stroke-dasharray="${ringC.toFixed(2)}" stroke-dashoffset="${ringOffset.toFixed(2)}"></circle>
        </svg>
        <span><strong>${capturedTasks} of ${totalTasks}</strong> tasks captured${teamFilter !== 'all' ? ` · @${escapeHtml(teamFilter)}` : ''}</span>
      </div>
      <span class="progress-right">
        ${inReviewCount > 0 ? `<span class="review-dot-text"><span class="dot"></span>${inReviewCount} in review</span>` : ''}
        <span style="display:inline-flex;align-items:center;gap:6px;">${openSectors} sector${openSectors === 1 ? '' : 's'} open <svg class="ui-chevron ${state.overviewProgressExpanded ? 'is-up' : 'is-down'}" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 3.5 4.5 4.5L6 12.5"/></svg></span>
      </span>
    </div>
    ${checklistHtml}

    <h3 class="section-label" id="overview-sectors-heading"><span>Sectors</span></h3>
    <div class="sectors-list">${sectorsHtml}</div>

    <h3 class="section-label"><span>General &amp; Units</span></h3>
    <div class="card coord-card" data-filter-from="general">
      ${renderAvatarTile('general', { size: 52, state: coord.state, role: 'general', showStatusDot: false, antennaSignal: state.activeSignals.general || null })}
      <div style="min-width:0;flex:1;">
        <div class="coord-name">General</div>
        <div class="coord-desc">${escapeHtml(coord.last_snippet || `${coord.backend || 'codex'}:${coord.model || 'default'} · plans, dispatches, and verifies results`)}</div>
      </div>
    </div>
    <div class="team-strip">${teamTilesHtml}</div>

  `;

  document.getElementById('toggle-progress-btn')?.addEventListener('click', () => {
    state.overviewProgressExpanded = !state.overviewProgressExpanded;
    renderOverview();
  });
  const viewport = panel.querySelector('.map-viewport');
  viewport.scrollLeft = mapX;
  viewport.scrollTop = mapY;
  panel.querySelectorAll('[data-toggle-sector]').forEach((el) => {
    el.addEventListener('click', (e) => {
      if (e.target.closest('[data-open-pipeline]') || e.target.closest(COMMS_FILTER_SELECTOR)) return;
      const tid = el.dataset.toggleSector;
      state.overviewExpandedSectors[tid] = !state.overviewExpandedSectors[tid];
      renderOverview();
    });
  });
  panel.querySelectorAll('[data-zone]').forEach(el => el.onclick = () => {
    const id = allSectors[Number(el.dataset.zone)].id;
    state.zone = state.zone===id ? null : id;
    state.overviewTeamFilter='all';
    renderOverview();
  });
  panel.querySelectorAll('[data-filter-team]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.zone = null;
      const target = btn.dataset.filterTeam;
      state.overviewTeamFilter = (target === 'all' || state.overviewTeamFilter === target) ? 'all' : target;
      renderOverview();
    });
  });
  panel.querySelectorAll('[data-open-pipeline]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      state.pipelineFollowLive = true;
      state.pipelineId = btn.dataset.openPipeline;
      resetPipelinePoseToStep(Math.max(0, (derivePipelines().find((p) => p.id === state.pipelineId)?.steps.length || 1) - 1));
      switchTab('pipelines');
    });
  });

}

// === RENDER: BOARD ===
function clearCommsFilters() {
  state.commsSearch = '';
  state.commsFrom = 'all';
  state.commsTo = 'all';
  state.commsSelectedSenders = [];
  state.commsMember = 'all';
  state.commsSector = '*';
  state.commsOpenDropdown = null;
}

function getFilteredCommsPosts() {
  const q = state.commsSearch.trim().toLowerCase();
  return state.posts.filter((p) => {
    if (state.commsSector !== '*' && (p.sector || 'main') !== state.commsSector) return false;
    if (state.commsFrom !== 'all' && p.sender !== state.commsFrom) return false;
    if (state.commsSelectedSenders.length > 0 && !state.commsSelectedSenders.includes(p.sender)) return false;
    if (state.commsTo !== 'all') {
      const mentions = p.mentions || [];
      if (state.commsTo === '__none__') {
        if (mentions.length > 0) return false;
      } else if (state.commsTo === '@all') {
        if (!mentions.includes('all')) return false;
      } else if (!mentions.includes(state.commsTo)) {
        return false;
      }
    }
    if (state.commsMember !== 'all') {
      if (p.sender !== state.commsMember && !(p.mentions || []).includes(state.commsMember)) return false;
    }
    if (q) {
      const hay = `#${p.seq} ${p.sender} ${(p.mentions || []).join(' ')} ${p.sector || ''} ${p.text || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  }).reverse();
}

function renderComms() {
  const panel = document.getElementById('panel-comms');
  const filtered = getFilteredCommsPosts();
  const sectors = state.status.sectors || [];
  const memberObj = state.commsMember !== 'all' ? getMember(state.commsMember) : null;
  const newAfterSeq = memberObj ? (memberObj.cursor || 0) : state.lastSeenHeadSeq;

  const sectorPillsHtml = [
    `<button type="button" class="sector-pill ${state.commsSector === '*' ? 'is-active' : ''}" data-pick-ch="*">All</button>`,
    ...sectors.map((ch) => {
      return `<span class="sector-pill ${state.commsSector === ch.name ? 'is-active' : ''} ${ch.archived ? 'is-archived' : ''}" data-pick-ch="${escapeHtml(ch.name)}" title="${escapeHtml(ch.topic || '')}">
        #${escapeHtml(ch.name)}${ch.archived ? ' (archived)' : ''}
      </span>`;
    }),
  ].join('');

  let insertedNewDivider = false;
  const postsHtml = filtered.map((p) => {
    let divider = '';
    if (!insertedNewDivider && newAfterSeq > 0 && p.seq > newAfterSeq) {
      insertedNewDivider = true;
      divider = '<div class="new-divider">New</div>';
    }
    const sender = getMember(p.sender);
    const kind = classifyPostKind(p);
    const kindBadge =
      p.is_captured ? '<span class="kind-chip captured">captured</span>'
        : p.is_stall ? '<span class="kind-chip stall">stalled</span>'
          : kind === 'bug' ? '<span class="kind-chip bug">bug</span>'
            : kind === 'fix' ? '<span class="kind-chip fix">fix</span>'
              : '';
    const recipients = renderRecipientHandles(p.mentions);
    const chTag = p.sector && p.sector !== 'main'
      ? `<span class="post-sector-tag" data-filter-sector="${escapeHtml(p.sector)}">#${escapeHtml(p.sector)}</span>`
      : `<span class="post-sector-tag" data-filter-sector="main">#main</span>`;

    const cls = [
      'comms-post',
      state.selectedCommsSeq === p.seq ? 'is-selected' : '',
      state.highlightedCommsSeq === p.seq ? 'is-highlighted' : '',
    ].filter(Boolean).join(' ');

    return `${divider}<article class="${cls}" id="post-${p.seq}" data-post-seq="${p.seq}">
      <div data-filter-from="${escapeHtml(p.sender)}">
        ${renderAvatarTile(p.sender, {
          size: 38,
          state: sender ? sender.state : 'standby',
          role: sender ? sender.role : 'soldier',
          showStatusDot: false,
          antennaSignal: state.activeSignals[p.sender] || null,
        })}
      </div>
      <div class="comms-post-main">
        <div class="comms-post-header">
          <div class="comms-post-who">
            <span class="sender-handle" data-filter-from="${escapeHtml(p.sender)}">@${escapeHtml(p.sender)}</span>
            ${recipients ? `<span class="recipient-arrow">→</span>${recipients}` : ''}
            ${chTag}
            ${kindBadge}
          </div>
          <div class="comms-post-meta">
            <a class="seq-link" data-jump-seq="${p.seq}">#${p.seq}</a>
            <span>· ${escapeHtml(formatShortTime(p.ts))}</span>
          </div>
        </div>
        <div class="comms-post-body">
          ${formatMarkdownBody(p.text)}
        </div>
      </div>
    </article>`;
  }).join('');

  const hasActiveFilter = state.commsFrom !== 'all' || state.commsTo !== 'all' || state.commsSelectedSenders.length > 0 || state.commsMember !== 'all' || state.commsSector !== '*';
  const showFiltersRow = state.commsFiltersOpen;

  const senderCounts = {};
  state.posts.forEach((p) => {
    senderCounts[p.sender] = (senderCounts[p.sender] || 0) + 1;
  });
  const memberList = state.status.members || [];
  const fromLabel = state.commsFrom === 'all' ? 'From anyone' : `From @${state.commsFrom}`;
  const toLabel = state.commsTo === 'all'
    ? 'To anyone'
    : state.commsTo === '__none__'
      ? 'To no one'
      : state.commsTo === '@all'
        ? 'To @all'
        : `To @${state.commsTo}`;

  const fromOptions = [
    { value: 'all', label: 'From anyone' },
    ...memberList.map((m) => ({ value: m.name, label: `From @${m.name}` })),
  ];
  const toOptions = [
    { value: 'all', label: 'To anyone' },
    { value: '__none__', label: 'To no one' },
    { value: '@all', label: 'To @all' },
    ...memberList.map((m) => ({ value: m.name, label: `To @${m.name}` })),
  ];

  const chevronSvg = '<svg class="custom-select-chevron" width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m4 6 4 4 4-4"/></svg>';
  const searchSvg = '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/></svg>';
  const filterIconSvg = '<svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><path d="M2.5 4.5h11"/><path d="M4.5 8h7"/><path d="M6.5 11.5h3"/></svg>';

  const hasSenderSelection = state.commsSelectedSenders.length > 0;
  const senderPillsHtml = memberList.map((m) => {
    const count = senderCounts[m.name] || 0;
    const isIncluded = !hasSenderSelection || state.commsSelectedSenders.includes(m.name);
    const isRetired = m.state === 'retired';
    return `<button type="button" class="sender-count-pill ${isIncluded ? 'is-included' : 'is-dimmed'} ${isRetired ? 'is-retired' : ''}" data-pick-sender="${escapeHtml(m.name)}" aria-pressed="${isIncluded}" title="Toggle posts from @${escapeHtml(m.name)}">
      <span class="sender-pill-name">@${escapeHtml(m.name)}</span>
      <span class="sender-pill-count">${count}</span>
    </button>`;
  }).join('');

  panel.innerHTML = `
    <div class="search-bar-row">
      <div class="search-input-wrap">
        <span class="search-icon">${searchSvg}</span>
        <input id="comms-search" class="search-input" type="text" placeholder="Search" value="${escapeHtml(state.commsSearch)}" />
      </div>
      <button type="button" class="filter-toggle-btn ${showFiltersRow ? 'is-active' : ''}" id="btn-comms-filters-toggle" title="Toggle filters">${filterIconSvg}${hasActiveFilter ? '<span class="filter-active-dot" aria-hidden="true"></span>' : ''}</button>
    </div>

    ${showFiltersRow ? `
      <div class="comms-filters-row">
        <div class="comms-filters-left">
          <div class="custom-select ${state.commsOpenDropdown === 'from' ? 'is-open' : ''}" data-custom-select="from">
            <button type="button" class="custom-select-btn ${state.commsFrom !== 'all' ? 'is-filtered' : ''}" data-toggle-select="from" aria-haspopup="listbox" aria-expanded="${state.commsOpenDropdown === 'from'}">
              <span>${escapeHtml(fromLabel)}</span>
              ${chevronSvg}
            </button>
            <div class="custom-select-menu" role="listbox">
              ${fromOptions.map((opt) => `<button type="button" class="custom-select-option ${state.commsFrom === opt.value ? 'is-selected' : ''}" data-select-from="${escapeHtml(opt.value)}" role="option" aria-selected="${state.commsFrom === opt.value}">${escapeHtml(opt.label)}</button>`).join('')}
            </div>
          </div>
          <div class="custom-select ${state.commsOpenDropdown === 'to' ? 'is-open' : ''}" data-custom-select="to">
            <button type="button" class="custom-select-btn ${state.commsTo !== 'all' ? 'is-filtered' : ''}" data-toggle-select="to" aria-haspopup="listbox" aria-expanded="${state.commsOpenDropdown === 'to'}">
              <span>${escapeHtml(toLabel)}</span>
              ${chevronSvg}
            </button>
            <div class="custom-select-menu" role="listbox">
              ${toOptions.map((opt) => `<button type="button" class="custom-select-option ${state.commsTo === opt.value ? 'is-selected' : ''}" data-select-to="${escapeHtml(opt.value)}" role="option" aria-selected="${state.commsTo === opt.value}">${escapeHtml(opt.label)}</button>`).join('')}
            </div>
          </div>
        </div>
        <button type="button" class="follow-switch-btn ${state.commsFollow ? 'is-on' : ''}" id="btn-comms-follow" title="Auto-scroll on new posts (f)">
          <span class="follow-switch-track"><span class="follow-switch-thumb"></span></span>
          <span>Follow</span>
        </button>
      </div>
      <div class="comms-sender-row">
        <div class="comms-sender-pills">${senderPillsHtml}</div>
        <button type="button" class="sender-count-pill" id="btn-comms-clear" title="Clear all filters">Clear</button>
      </div>
      ${sectors.length > 1 ? `<div class="sector-bar">${sectorPillsHtml}</div>` : ''}
    ` : ''}

    <div class="comms-feed" id="comms-feed">
      ${postsHtml || '<p style="color:var(--text-muted);padding:16px 0;">No messages match your filter.</p>'}
    </div>

    <button type="button" class="floating-oldest-btn" id="btn-comms-oldest"><svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 3v10"/><path d="m4.5 9.5 3.5 3.5 3.5-3.5"/></svg><span>Oldest</span></button>
  `;

  document.getElementById('comms-search').addEventListener('input', (e) => {
    state.commsSearch = e.target.value;
    const pos = e.target.selectionStart;
    renderComms();
    const next = document.getElementById('comms-search');
    if (next) { next.focus(); next.setSelectionRange(pos, pos); }
  });
  document.getElementById('btn-comms-filters-toggle')?.addEventListener('click', () => {
    state.commsFiltersOpen = !state.commsFiltersOpen;
    if (!state.commsFiltersOpen) state.commsOpenDropdown = null;
    renderComms();
  });
  panel.querySelectorAll('[data-toggle-select]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.stopPropagation();
      const key = btn.dataset.toggleSelect;
      state.commsOpenDropdown = state.commsOpenDropdown === key ? null : key;
      renderComms();
    });
  });
  panel.querySelectorAll('[data-select-from]').forEach((opt) => {
    opt.addEventListener('click', (e) => {
      e.stopPropagation();
      state.commsFrom = opt.dataset.selectFrom;
      state.commsMember = 'all';
      state.commsOpenDropdown = null;
      renderComms();
    });
  });
  panel.querySelectorAll('[data-select-to]').forEach((opt) => {
    opt.addEventListener('click', (e) => {
      e.stopPropagation();
      state.commsTo = opt.dataset.selectTo;
      state.commsMember = 'all';
      state.commsOpenDropdown = null;
      renderComms();
    });
  });
  panel.querySelectorAll('[data-pick-sender]').forEach((pill) => {
    pill.addEventListener('click', () => {
      const name = pill.dataset.pickSender;
      state.commsMember = 'all';
      state.commsOpenDropdown = null;
      const cur = state.commsSelectedSenders.slice();
      const idx = cur.indexOf(name);
      if (idx >= 0) {
        cur.splice(idx, 1);
      } else {
        cur.push(name);
      }
      const totalMembers = (state.status.members || []).length;
      state.commsSelectedSenders = (cur.length === 0 || (totalMembers > 0 && cur.length >= totalMembers)) ? [] : cur;
      renderComms();
    });
  });
  document.getElementById('btn-comms-clear')?.addEventListener('click', () => {
    clearCommsFilters();
    renderComms();
    document.getElementById('btn-comms-clear')?.focus({ preventScroll: true });
  });
  document.getElementById('btn-comms-follow')?.addEventListener('click', () => {
    state.commsFollow = !state.commsFollow;
    renderComms();
    showToast(`Follow ${state.commsFollow ? 'enabled' : 'paused'}`);
  });
  document.getElementById('btn-comms-oldest')?.addEventListener('click', () => {
    const feed = document.getElementById('comms-feed');
    feed?.lastElementChild?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });
  updateFloatingOldestVisibility();
  panel.querySelectorAll('[data-pick-ch]').forEach((el) => {
    el.addEventListener('click', () => {
      state.commsSector = el.dataset.pickCh;
      renderComms();
    });
  });
  panel.querySelectorAll('[data-jump-seq]').forEach((el) => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      jumpToCommsPost(Number(el.dataset.jumpSeq));
    });
  });

}

function jumpToCommsPost(seq) {
  state.highlightedCommsSeq = seq;
  state.selectedCommsSeq = seq;
  if (state.activeTab !== 'comms') switchTab('comms');
  else renderComms();
  setTimeout(() => {
    const el = document.getElementById(`post-${seq}`);
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, 40);
  setTimeout(() => {
    if (state.highlightedCommsSeq === seq) state.highlightedCommsSeq = null;
  }, 1700);
}

// === RENDER: MEMBERS ===
function renderMembers() {
  const panel = document.getElementById('panel-members');
  const q = state.memberSearch.trim().toLowerCase();
  const members = state.status.members || [];
  const match = (m) => !q || `${m.name} ${m.role} ${m.backend} ${m.model} ${m.workspace_mode} ${m.last_snippet || ''} ${(m.sectors || []).join(' ')}`.toLowerCase().includes(q);

  const coord = members.find((m) => m.name === 'general');
  const active = members.filter((m) => m.name !== 'general' && m.state === 'deployed' && match(m));
  const standby = members.filter((m) => m.name !== 'general' && (m.state === 'standby' || m.state === 'halted') && match(m));
  const retired = members.filter((m) => m.name !== 'general' && m.state === 'retired' && match(m));

  const renderRow = (m) => {
    const statusInfo = describeMemberVisualStatus(m, m.state, { isSending: state.activeSignals[m.name] === 'send' });
    const spec = state.models.find(r=>r.id===m.model && r.backend===m.backend);
    const seqText = m.last_seq ? ` · #${m.last_seq}` : '';
    const briefText = state.plan.tasks?.[m.name] || (m.name === 'general' ? 'Coordinates soldiers, splits tasks, reviews outcomes.' : `${m.role} added by @${m.added_by || 'general'}`);
    const chChips = (m.sectors || ['main']).map((c) => `#${c}`).join(' ');
    const wsClass = m.workspace_mode === 'worktree' ? 'worktree' : m.workspace_mode === 'branch' ? 'branch' : '';

    return `<div class="member-row" role="button" tabindex="0" data-overview-member="${escapeHtml(m.name)}">
      <div class="member-row-left">
        ${renderAvatarTile(m.name, { size: 46, state: m.state, role: m.role, antennaSignal: state.activeSignals[m.name] || null })}
        <div style="min-width:0;flex:1;">
          <div class="member-row-name">
            <span>@${escapeHtml(m.name)}</span>
            ${renderTierBadge(m.tier)}<span class="role-chip ${escapeHtml(m.role)}">${escapeHtml(m.role)}</span>
            <span class="status-micro-pill ${escapeHtml(statusInfo.tone)}">${escapeHtml(statusInfo.icon)} ${escapeHtml(statusInfo.label)}</span>
            <span class="ws-chip ${wsClass}" title="${escapeHtml(m.workspace_path || '')}">${escapeHtml(m.workspace_mode || 'inherit')}</span>
          </div>
          <div class="member-row-sub">${escapeHtml(briefText)}</div>
          <div class="member-row-action">${escapeHtml(m.last_snippet || (m.state === 'retired' ? 'Permanently retired' : 'No posts yet'))}</div>
          <div class="member-row-tags">
            <span>${escapeHtml(chChips)}</span>
            ${m.added_by ? `<span>· by @${escapeHtml(m.added_by)}</span>` : ''}
            ${m.forked_from ? `<span>· fork:@${escapeHtml(m.forked_from)}</span>` : ''}
          </div>
          ${m.error ? `<div class="member-error-banner">⚠ ${escapeHtml(m.error)}</div>` : ''}
        </div>
      </div>
      <div class="member-row-meta">${escapeHtml(m.backend)}:${escapeHtml(m.model)}${seqText}<br>
        ${spec ? 'Strength '+spec.strength+'/5 · Speed '+spec.speed+'/5' : ''}
      </div>
    </div>`;
  };

  panel.innerHTML = `
    <div class="search-bar-row">
      <div class="search-input-wrap">
        <span class="search-icon">🔍</span>
        <input id="member-search" class="search-input" type="text" placeholder="Search members, role, backend, model..." value="${escapeHtml(state.memberSearch)}" />
      </div>
    </div>

    ${coord && match(coord) ? renderRow(coord) : ''}

    <div class="members-group-title">Active <span style="color:var(--text-dim);">${active.length}</span></div>
    ${active.map(renderRow).join('') || '<div style="color:var(--text-muted);padding:8px 10px;">No active soldiers.</div>'}

    <div class="members-group-title">Standing by <span style="color:var(--text-dim);">${standby.length}</span></div>
    ${standby.map(renderRow).join('') || '<div style="color:var(--text-muted);padding:8px 10px;">No standing by soldiers.</div>'}

    ${retired.length ? `
      <div class="members-group-title" style="cursor:pointer;" id="toggle-retired">
        <span>${state.retiredExpanded ? '▾' : '▸'} Retired</span>
        <span style="color:var(--text-dim);">${retired.length}</span>
      </div>
      ${state.retiredExpanded ? retired.map(renderRow).join('') : ''}
    ` : ''}
  `;

  panel.querySelectorAll('.member-row').forEach(row => {
    row.onkeydown = e => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openOverviewForMember(row.dataset.overviewMember);
      }
    };
  });
  document.getElementById('member-search').addEventListener('input', (e) => {
    state.memberSearch = e.target.value;
    const pos = e.target.selectionStart;
    renderMembers();
    const next = document.getElementById('member-search');
    if (next) { next.focus(); next.setSelectionRange(pos, pos); }
  });
  document.getElementById('toggle-retired')?.addEventListener('click', () => {
    state.retiredExpanded = !state.retiredExpanded;
    renderMembers();
  });
}

// === RENDER: GRAPH (TOP-DOWN ANT COLONY) ===
function stopGraphPlay() {
  state.graphPlaying = false;
  if (state.graphPlayTimer) {
    clearTimeout(state.graphPlayTimer);
    state.graphPlayTimer = null;
  }
}

function scheduleNextGraphStep() {
  if (!state.graphPlaying) return;
  const maxSeq = state.posts.length;
  if (state.graphSeq >= maxSeq) {
    stopGraphPlay();
    state.graphFollowLive = true;
    renderGraph();
    syncHeader();
    return;
  }
  const delayMs = 1400;
  state.graphPlayTimer = setTimeout(() => {
    if (!state.graphPlaying) return;
    state.graphSeq += 1;
    const stepPost = state.posts[state.graphSeq - 1];
    syncHeader();
    if (stepPost) triggerAntennaSignal(stepPost.sender, Math.min(1800, delayMs));
    else renderGraph();
    scheduleNextGraphStep();
  }, delayMs);
}

function toggleGraphPlay() {
  if (state.graphPlaying) {
    stopGraphPlay();
    renderGraph();
    return;
  }
  if (!state.posts.length) return;
  state.graphFollowLive = false;
  if (state.graphSeq >= state.posts.length) state.graphSeq = 1;
  state.graphPlaying = true;
  triggerAntennaSignal(state.posts[state.graphSeq - 1].sender, 1350);
  syncHeader();
  scheduleNextGraphStep();
}

function buildGraphView() {
  const members = state.status.members || [];
  const maxSeq = state.posts.length;

  if (maxSeq === 0) {
    state.graphSeq = 0;
  } else {
    if (state.graphFollowLive || state.graphSeq < 1) state.graphSeq = maxSeq;
    if (state.graphSeq > maxSeq) state.graphSeq = maxSeq;
  }

  const currentPost = maxSeq > 0 ? state.posts[state.graphSeq - 1] : null;
  const visiblePosts = maxSeq > 0 ? state.posts.slice(0, state.graphSeq) : [];
  const isAtLive = state.graphFollowLive || state.graphSeq === maxSeq;

  const {svg,roster} = buildRadar({
    members, visiblePosts, currentPost, activeSignals: state.activeSignals,
    mentions: state.graphMode === 'mentions', hideInactive: state.graphHideInactive,
    escape: escapeHtml,
  });

  const elapsed = currentPost && state.posts[0] ? elapsedSecondsBetween(state.posts[0].ts, currentPost.ts) : 0;
  const metaHtml = currentPost
    ? `<strong>${state.graphSeq} of ${maxSeq}</strong> · #${currentPost.seq} at ${escapeHtml(formatShortTime(currentPost.ts))} (+${elapsed}s)`
    : 'No posts yet';

  const recipientsLabel = currentPost ? renderRecipientHandles(currentPost.mentions) : '';
  const cardHtml = currentPost ? `
    <div class="comms-post-header">
      <div class="comms-post-who">
        <span class="sender-handle" data-filter-from="${escapeHtml(currentPost.sender)}">@${escapeHtml(currentPost.sender)}</span>
        ${recipientsLabel ? `<span class="recipient-arrow">→</span>${recipientsLabel}` : ''}
        ${currentPost.is_captured ? '<span class="kind-chip captured">captured</span>' : currentPost.is_stall ? '<span class="kind-chip stall">stalled</span>' : ''}
      </div>
      <div class="comms-post-meta">
        <a class="seq-link" data-jump-seq="${currentPost.seq}">#${currentPost.seq}</a>
        <span>· ${escapeHtml(formatShortTime(currentPost.ts))}</span>
      </div>
    </div>
    <div class="comms-post-body">${formatMarkdownBody(currentPost.text)}</div>
  ` : '<div style="color:var(--text-muted);">Standby for the first Board post.</div>';

  return { svg, roster, metaHtml, cardHtml, maxSeq, isAtLive, currentPost };
}

function bindGraphCardLinks(root) {
  root.querySelectorAll('[data-jump-seq]').forEach((el) => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      jumpToCommsPost(Number(el.dataset.jumpSeq));
    });
  });
}

let graphNeedsCenter = true;

function centerStageOnGeneral(stage) {
  if (!stage) return;
  const maxLeft = Math.max(0, stage.scrollWidth - stage.clientWidth);
  const maxTop = Math.max(0, stage.scrollHeight - stage.clientHeight);
  const coord = stage.querySelector('[data-overview-member="general"]');
  if (coord && (maxLeft > 0 || maxTop > 0)) {
    const sRect = stage.getBoundingClientRect();
    const cRect = coord.getBoundingClientRect();
    if (sRect.width > 0 && cRect.width > 0) {
      const targetLeft = stage.scrollLeft + (cRect.left + cRect.width / 2) - (sRect.left + sRect.width / 2);
      stage.scrollLeft = Math.max(0, Math.min(maxLeft, targetLeft));
      if (maxTop > 0) {
        const targetTop = stage.scrollTop + (cRect.top + cRect.height / 2) - (sRect.top + sRect.height / 2);
        stage.scrollTop = Math.max(0, Math.min(maxTop, targetTop));
      }
      return;
    }
  }
  stage.scrollLeft = maxLeft / 2;
}

function renderGraph() {
  const panel = document.getElementById('panel-graph');
  const rosterTop = document.getElementById('g-roster')?.scrollTop || 0;
  const prevStage = document.getElementById('colony-stage');
  const prevScrollLeft = prevStage ? prevStage.scrollLeft : 0;
  const prevScrollTop = prevStage ? prevStage.scrollTop : 0;
  const view = buildGraphView();
  const { maxSeq, isAtLive } = view;

  panel.innerHTML = `
    <section class="scope-console">
      <div class="scope-toolbar">
        <div class="seg-toggle">
          <button type="button" class="seg-btn ${state.graphMode==='radar'?'is-active':''}" data-gmode="radar">Radar</button>
          <button type="button" class="seg-btn ${state.graphMode==='mentions'?'is-active':''}" data-gmode="mentions">Mentions</button>
        </div>
        <button type="button" class="ctrl-btn" id="g-hide-inactive">${state.graphHideInactive?'Show all':'Hide inactive'}</button>
      </div>
      <div class="scope-layout">
        <div class="colony-stage" id="colony-stage">${view.svg}</div>
        <aside class="scope-side">
          <div class="scope-head"><strong>Transmission</strong><span id="g-meta">${view.metaHtml}</span></div>
          <div class="selected-post-card" id="g-card">${view.cardHtml}</div>
          <div class="scope-head scope-columns"><strong>Units</strong><span title="Transmitted">TX</span><span title="Received">RX</span></div>
          <div id="g-roster">${view.roster}</div>
          <div class="scope-key">${state.graphMode==='mentions'?'Arrows show direction · Numbers count exchanges':'<span>TX</span> Sender &nbsp; <span>RX</span> Receiver · Thicker lines indicate more traffic'}</div>
        </aside>
      </div>
    <div class="graph-controls">
      <div class="graph-scrubber-row">
        <button type="button" class="icon-btn" id="g-first" title="First (#1)">⏮</button>
        <button type="button" class="icon-btn" id="g-prev" title="Previous ([)">‹</button>
        <button type="button" class="icon-btn" id="g-play" title="Play / Pause">${state.graphPlaying ? '⏸' : '▶'}</button>
        <input type="range" class="graph-slider" id="g-slider" aria-label="Message timeline" min="${maxSeq ? 1 : 0}" max="${maxSeq}" value="${state.graphSeq}" ${maxSeq ? '' : 'disabled'} />
        <button type="button" class="icon-btn" id="g-next" title="Next (])">›</button>
        <button type="button" class="graph-live-btn ${isAtLive ? 'is-active' : ''}" id="g-live" title="Jump to live">● Live</button>
      </div>
    </div>
    </section>
  `;

  document.getElementById('g-roster').scrollTop = rosterTop;
  const stage = document.getElementById('colony-stage');
  if (graphNeedsCenter || !prevStage) {
    graphNeedsCenter = false;
    centerStageOnGeneral(stage);
    requestAnimationFrame(() => centerStageOnGeneral(document.getElementById('colony-stage')));
  } else if (stage) {
    stage.scrollLeft = prevScrollLeft;
    stage.scrollTop = prevScrollTop;
  }

  const applySeq = (nextSeq, snapLive = false) => {
    stopGraphPlay();
    state.graphSeq = Math.max(maxSeq ? 1 : 0, Math.min(maxSeq, nextSeq));
    state.graphFollowLive = snapLive || state.graphSeq === maxSeq;
    syncHeader();
    const post = state.posts[state.graphSeq - 1];
    if (post) triggerAntennaSignal(post.sender, 1700);
    else renderGraph();
  };

  document.getElementById('g-first').addEventListener('click', () => applySeq(1, false));
  document.getElementById('g-prev').addEventListener('click', () => applySeq(state.graphSeq - 1, false));
  document.getElementById('g-next').addEventListener('click', () => applySeq(state.graphSeq + 1, false));
  document.getElementById('g-live').addEventListener('click', () => applySeq(maxSeq, true));
  document.getElementById('g-play').addEventListener('click', toggleGraphPlay);
  document.getElementById('g-slider').addEventListener('input', (e) => {
    // Update only the stage, label and card so the slider itself is not replaced mid-drag.
    stopGraphPlay();
    state.graphSeq = Math.max(maxSeq ? 1 : 0, Math.min(maxSeq, Number(e.target.value)));
    state.graphFollowLive = state.graphSeq === maxSeq;
    syncHeader();
    const v = buildGraphView();
    const sEl = document.getElementById('colony-stage');
    const sl = sEl.scrollLeft;
    const st = sEl.scrollTop;
    sEl.innerHTML = v.svg;
    document.getElementById('g-roster').innerHTML = v.roster;
    sEl.scrollLeft = sl;
    sEl.scrollTop = st;
    document.getElementById('g-meta').innerHTML = v.metaHtml;
    const card = document.getElementById('g-card');
    card.innerHTML = v.cardHtml;
    card.scrollTop = 0;
    bindGraphCardLinks(card);
    document.getElementById('g-live').classList.toggle('is-active', v.isAtLive);
    document.getElementById('g-play').textContent = '▶';
  });
  document.getElementById('g-slider').addEventListener('change', () => renderGraph());
  document.getElementById('g-hide-inactive')?.addEventListener('click', () => { state.graphHideInactive = !state.graphHideInactive; graphNeedsCenter = true; renderGraph(); });
  panel.querySelectorAll('[data-gmode]').forEach((btn) => {
    btn.addEventListener('click', () => { state.graphMode = btn.dataset.gmode; graphNeedsCenter = true; renderGraph(); });
  });
  bindGraphCardLinks(panel);
}

// === RENDER: PIPELINES (LIVE SIDE-VIEW FOOD-HANDOFF RELAY) ===
function getActivePipeline(pipelinesList = null) {
  const list = pipelinesList || derivePipelines();
  return list.find((p) => p.id === state.pipelineId) || list[0] || null;
}

function stationPercentX(pipeline, memberName) {
  const idx = pipeline.stations.indexOf(memberName);
  const count = pipeline.stations.length;
  if (idx < 0 || count <= 1) return 50;
  return 13 + (idx / (count - 1)) * 74;
}

function clearPipelineAnimTimers() {
  state.pipelineAnimTimers.forEach((t) => clearTimeout(t));
  state.pipelineAnimTimers = [];
}

function stopPipelinePlay() {
  state.pipelinePlaying = false;
  if (state.pipelinePlayTimer) {
    clearInterval(state.pipelinePlayTimer);
    state.pipelinePlayTimer = null;
  }
}

function resetPipelinePoseToStep(idx, pipelinesList = null) {
  clearPipelineAnimTimers();
  const pipe = getActivePipeline(pipelinesList);
  if (!pipe || !pipe.steps.length) {
    state.pipelineStepIdx = 0;
    state.pipelineAnimating = false;
    state.pipelineCarrier = null;
    state.pipelineSparkAt = null;
    state.pipelineHolder = pipe?.stations?.[0] || null;
    state.pipelineFood = 'task';
    return;
  }
  const step = pipe.steps[Math.max(0, Math.min(idx, pipe.steps.length - 1))];
  state.pipelineStepIdx = step.index;
  state.pipelineAnimating = false;
  state.pipelineCarrier = null;
  state.pipelineSparkAt = null;
  state.pipelineHolder = step.to;
  state.pipelineFood = step.foodType;
}

function playPipelineStepTransition(targetIdx) {
  const pipe = getActivePipeline();
  if (!pipe || !pipe.steps.length) return;
  const step = pipe.steps[Math.max(0, Math.min(targetIdx, pipe.steps.length - 1))];
  if (!step) return;

  clearPipelineAnimTimers();
  state.pipelineStepIdx = step.index;
  const fromX = stationPercentX(pipe, step.from);
  const toX = stationPercentX(pipe, step.to);
  const goingRight = toX > fromX;
  const stopX = goingRight ? toX - 9 : toX + 9;

  // Phase 1: sender wakes, picks up morsel, walks toward recipient
  state.pipelineAnimating = true;
  state.pipelineHolder = null;
  state.pipelineSparkAt = null;
  state.pipelineCarrier = {
    id: step.from,
    to: step.to,
    foodType: step.foodType,
    x: fromX,
    facing: goingRight ? 'right' : 'left',
    state: 'walking',
    phase: 'outbound',
    signal: null,
  };
  renderPipelines();

  state.pipelineAnimTimers.push(setTimeout(() => {
    if (!state.pipelineCarrier) return;
    state.pipelineCarrier.x = stopX;
    const actorEl = document.querySelector(`.tunnel-ant-actor[data-actor="${CSS.escape(step.from)}"]`);
    if (actorEl) {
      actorEl.style.transition = 'left 780ms cubic-bezier(.35,0,.25,1)';
      actorEl.style.left = `${stopX}%`;
    }
  }, 40));

  // Phase 2: arrive, tap glowing antennae, spark + handoff
  state.pipelineAnimTimers.push(setTimeout(() => {
    if (!state.pipelineCarrier) return;
    state.pipelineCarrier.signal = 'send';
    state.pipelineCarrier.phase = 'handoff';
    state.pipelineSparkAt = (stopX + toX) / 2;
    state.pipelineHolder = step.to;
    state.pipelineFood = step.foodType;
    renderPipelines();
  }, 850));

  // Phase 3: sender turns back home; recipient works in place
  state.pipelineAnimTimers.push(setTimeout(() => {
    if (!state.pipelineCarrier) return;
    state.pipelineCarrier.foodType = null;
    state.pipelineCarrier.signal = null;
    state.pipelineCarrier.phase = 'return';
    state.pipelineCarrier.facing = goingRight ? 'left' : 'right';
    state.pipelineSparkAt = null;
    renderPipelines();

    state.pipelineAnimTimers.push(setTimeout(() => {
      const actorEl = document.querySelector(`.tunnel-ant-actor[data-actor="${CSS.escape(step.from)}"]`);
      if (actorEl) {
        actorEl.style.transition = 'left 680ms cubic-bezier(.35,0,.25,1)';
        actorEl.style.left = `${fromX}%`;
      }
    }, 30));
  }, 1350));

  // Phase 4: sender sleeps (Z); holder remains deployed/holding
  state.pipelineAnimTimers.push(setTimeout(() => {
    state.pipelineAnimating = false;
    state.pipelineCarrier = null;
    renderPipelines();
  }, 2080));
}

function seekPipeline(index) {
  stopPipelinePlay();
  const last = (getActivePipeline()?.steps.length || 0) - 1;
  state.pipelineFollowLive = index >= last;
  syncHeader();
  if (last >= 0) playPipelineStepTransition(Math.min(index, last));
  else renderPipelines();
}

function togglePipelinePlay() {
  if (state.pipelinePlaying) {
    stopPipelinePlay();
    renderPipelines();
    return;
  }
  const pipe = getActivePipeline();
  if (!pipe || !pipe.steps.length) return;
  state.pipelineFollowLive = false;
  syncHeader();
  state.pipelinePlaying = true;
  if (state.pipelineStepIdx >= pipe.steps.length - 1) state.pipelineStepIdx = -1;
  const runNext = () => {
    const p = getActivePipeline();
    if (!p || !p.steps.length) { stopPipelinePlay(); return; }
    const next = state.pipelineStepIdx + 1;
    if (next >= p.steps.length) {
      stopPipelinePlay();
      state.pipelineFollowLive = true;
      syncHeader();
      renderPipelines();
      return;
    }
    playPipelineStepTransition(next);
  };
  runNext();
  state.pipelinePlayTimer = setInterval(runNext, 2500);
}

function renderPipelines() {
  const panel = document.getElementById('panel-pipelines');
  const pipelines = derivePipelines();
  const pipe = getActivePipeline(pipelines);
  if (!pipe) {
    panel.innerHTML = '<div class="card pipeline-empty">Add soldiers to visualize individual pipelines here.</div>';
    return;
  }
  state.pipelineId = pipe.id;
  const hasSteps = pipe.steps.length > 0;
  const step = hasSteps ? (pipe.steps[Math.min(state.pipelineStepIdx, pipe.steps.length - 1)] || pipe.steps[0]) : null;
  if (step) state.pipelineStepIdx = step.index;

  const pillsHtml = pipelines.map((p) => {
    const last = p.steps[p.steps.length - 1];
    const dot = last ? `<span class="food-dot ${last.foodType}"></span>` : '';
    return `<button type="button" class="ctrl-btn ${p.id === pipe.id ? 'is-active' : ''}" data-pick-pipe="${escapeHtml(p.id)}">
      ${dot}<span>${escapeHtml(p.title)}</span><span class="pipeline-pill-count">${p.steps.length}</span>
    </button>`;
  }).join('');

  const stripHtml = hasSteps
    ? pipe.steps.map((s) => {
        const cls = [
          'step-chip',
          s.index === state.pipelineStepIdx ? 'is-active' : '',
          (s.kind === 'bug' || s.kind === 'stall') ? 'is-bug' : '',
          s.foodType === 'captured' ? 'is-captured' : '',
        ].filter(Boolean).join(' ');
        return `<button type="button" class="${cls}" data-pick-step="${s.index}">
          <span class="food-dot ${s.foodType}"></span>
          <span>${escapeHtml(s.label)}</span>
        </button>`;
      }).join('')
    : '<span style="font-size:12px;color:var(--text-muted);">No comms handoffs recorded for this pipeline yet.</span>';

  const stationsHtml = pipe.stations.map((name) => {
    const leftPct = stationPercentX(pipe, name);
    const m = getMember(name);
    const roleLabel = m ? m.role : 'member';
    const subExtra = m && m.workspace_mode && m.workspace_mode !== 'inherit' ? ` · ${m.workspace_mode}` : '';
    return `<div class="station-marker" style="left:${leftPct}%;">
      <span class="station-handle">@${escapeHtml(name)}</span>
      <span class="station-sub">${escapeHtml(roleLabel + subExtra)}</span>
    </div>`;
  }).join('');

  const antsHtml = pipe.stations.map((name) => {
    const m = getMember(name);
    const homeX = stationPercentX(pipe, name);
    const isCarrier = state.pipelineCarrier && state.pipelineCarrier.id === name;
    const isHandoffReceiver = state.pipelineCarrier && state.pipelineCarrier.phase === 'handoff' && state.pipelineCarrier.to === name;
    const isHolder = step && state.pipelineHolder === name;

    let x = homeX;
    let facing = 'right';
    let antState = m?.state === 'retired' ? 'retired' : 'standby';
    let food = null;
    let signal = state.activeSignals[name] || null;

    if (isCarrier) {
      x = state.pipelineCarrier.x;
      facing = state.pipelineCarrier.facing;
      antState = state.pipelineCarrier.phase === 'handoff' ? 'idle' : 'walking';
      food = state.pipelineCarrier.phase === 'outbound' || state.pipelineCarrier.phase === 'handoff'
        ? state.pipelineCarrier.foodType
        : null;
      signal = state.pipelineCarrier.signal;
    } else if (step) {
      const focusX = stationPercentX(pipe, step.from === name ? step.to : step.from);
      facing = focusX < homeX ? 'left' : 'right';
      if (isHandoffReceiver) {
        antState = 'idle';
        signal = null;
        food = state.pipelineCarrier.phase === 'handoff' ? null : state.pipelineFood;
      } else if (isHolder && antState !== 'retired') {
        antState = 'deployed';
        food = state.pipelineFood;
      } else if (m?.state === 'deployed' && !state.pipelineCarrier) {
        antState = 'deployed';
      }
    } else if (m?.state === 'deployed') {
      antState = 'deployed';
    }

    let actionPillHtml = '';
    if (isCarrier && state.pipelineCarrier.phase === 'handoff') {
      actionPillHtml = '<span class="pipeline-action-pill send">📡 Passing</span>';
    } else if (isCarrier && state.pipelineCarrier.phase === 'outbound') {
      actionPillHtml = '<span class="pipeline-action-pill deployed">🚶 Carrying</span>';
    } else if (isHolder && !isHandoffReceiver && step) {
      const holderMap = {
        task: { cls: 'deployed', text: '✎ Implementing' },
        review: { cls: 'deployed', text: '🔍 Verifying' },
        bug: { cls: 'bug', text: '🐛 Fixing bug' },
        captured: { cls: 'captured', text: '✓ Approved' },
      };
      const meta = holderMap[state.pipelineFood] || holderMap.task;
      actionPillHtml = `<span class="pipeline-action-pill ${meta.cls}">${meta.text}</span>`;
    }

    const actorCls = isCarrier ? 'tunnel-ant-actor is-moving' : 'tunnel-ant-actor';
    return `<div class="${actorCls}" data-actor="${escapeHtml(name)}" data-overview-member="${escapeHtml(name)}" style="left:${x}%;">
      ${actionPillHtml}
      ${renderSideAntSVG(name, {
        state: antState,
        role: m?.role || '',
        facing,
        foodType: food,
        antennaSignal: signal,
        width: 72,
        height: 54,
        showZ: true,
      })}
    </div>`;
  }).join('');

  const sparkHtml = state.pipelineSparkAt !== null
    ? `<div class="antenna-spark" style="left:${state.pipelineSparkAt}%;"></div>`
    : '';

  const stageLabel = !step
    ? `${pipe.title}: standing by for handoffs`
    : state.pipelineCarrier
      ? state.pipelineCarrier.phase === 'outbound'
        ? `@${state.pipelineCarrier.id} carrying ${state.pipelineCarrier.foodType} morsel → @${state.pipelineCarrier.to}`
        : state.pipelineCarrier.phase === 'handoff'
          ? `Antenna tap! @${state.pipelineCarrier.id} ⇄ @${state.pipelineCarrier.to}`
          : `@${state.pipelineCarrier.id} returning to sleep (Z) · @${state.pipelineHolder} deployed in place`
      : `@${step.to} holding ${step.foodType} morsel · others sleeping (Z)`;

  panel.innerHTML = `
    <div class="pipeline-toolbar">
      <div class="pipeline-pills">${pillsHtml}</div>
      <div class="pipeline-divider" aria-hidden="true"></div>
      <div class="pipeline-player">
        <button type="button" class="ctrl-btn is-accent" id="p-first" title="First step" ${hasSteps ? '' : 'disabled'}>⏮ First</button>
        <button type="button" class="ctrl-btn" id="p-prev" ${hasSteps ? '' : 'disabled'}>‹ Prev</button>
        <button type="button" class="ctrl-btn ${state.pipelinePlaying ? 'is-active' : ''}" id="p-play" ${hasSteps ? '' : 'disabled'}>${state.pipelinePlaying ? '⏸ Pause' : '▶ Play Relay'}</button>
        <button type="button" class="ctrl-btn" id="p-next" ${hasSteps ? '' : 'disabled'}>Next ›</button>
        <button type="button" class="graph-live-btn ${state.pipelineFollowLive ? 'is-active' : ''}" id="p-live" aria-pressed="${state.pipelineFollowLive}" title="Follow the latest step in this pipeline">● Live</button>
      </div>
    </div>

    <div class="step-strip">${stripHtml}</div>

    <div class="tunnel-stage">
      <div class="tunnel-stage-status">
        <span>${step ? `<span class="food-dot ${step.foodType}" style="margin-right:6px;vertical-align:middle;"></span>` : ''}${escapeHtml(stageLabel)}</span>
      </div>
      <div class="tunnel-floor-line"></div>
      ${sparkHtml}
      ${antsHtml}
      ${stationsHtml}
    </div>

    <div class="card pipeline-detail">
      ${step ? `
        <div class="comms-post-header">
          <div class="comms-post-who">
            <span class="kind-chip ${step.kind === 'bug' ? 'bug' : step.kind === 'stall' ? 'stall' : step.foodType === 'captured' ? 'captured' : step.kind === 'handoff' ? 'handoff' : 'fix'}">${escapeHtml(step.kind)}</span>
            <span class="sender-handle">${escapeHtml(step.title)}</span>
            <span class="post-sector-tag" data-filter-sector="${escapeHtml(step.sector || 'main')}">#${escapeHtml(step.sector || 'main')}</span>
          </div>
          <a class="seq-link" data-jump-seq="${step.postSeq}">Post #${step.postSeq}</a>
        </div>
        <div class="comms-post-body">${formatMarkdownBody(step.detail)}</div>
        <div class="pipeline-detail-output">${escapeHtml(step.output)}</div>
      ` : '<div class="comms-post-body"><p>Send a task mention to start this pipeline relay.</p></div>'}
      <div style="display:flex;gap:14px;flex-wrap:wrap;margin-top:10px;font-size:11.5px;color:var(--text-dim);">
        <span class="legend-item"><span class="food-dot task"></span>Task crumb</span>
        <span class="legend-item"><span class="food-dot review"></span>Review parcel</span>
        <span class="legend-item"><span class="food-dot bug"></span>Bug berry (bounce back)</span>
        <span class="legend-item"><span class="food-dot captured"></span>Approved crystal</span>
      </div>
    </div>
  `;

  const strip = panel.querySelector('.step-strip');
  const current = strip.querySelector('.is-active');
  if (current) strip.scrollLeft = current.getBoundingClientRect().left - strip.getBoundingClientRect().left
    - (strip.clientWidth - current.offsetWidth) / 2;

  panel.querySelectorAll('[data-pick-pipe]').forEach((btn) => {
    btn.addEventListener('click', () => {
      stopPipelinePlay();
      state.pipelineId = btn.dataset.pickPipe;
      state.pipelineFollowLive = true;
      resetPipelinePoseToStep(Infinity);
      syncHeader();
      renderPipelines();
    });
  });
  panel.querySelectorAll('[data-pick-step]').forEach((btn) => {
    btn.addEventListener('click', () => seekPipeline(Number(btn.dataset.pickStep)));
  });
  document.getElementById('p-first').onclick = () => seekPipeline(0);
  document.getElementById('p-prev').onclick = () => seekPipeline(Math.max(0, state.pipelineStepIdx - 1));
  document.getElementById('p-next').onclick = () => seekPipeline((state.pipelineStepIdx + 1) % pipe.steps.length);
  document.getElementById('p-live').onclick = () => seekPipeline(Infinity);
  document.getElementById('p-play')?.addEventListener('click', togglePipelinePlay);
  panel.querySelectorAll('[data-jump-seq]').forEach((el) => {
    el.addEventListener('click', (e) => {
      e.preventDefault();
      jumpToCommsPost(Number(el.dataset.jumpSeq));
    });
  });
}

// === MODALS ===
function openModal(html) {
  const backdrop = document.getElementById('modal-backdrop');
  const card = document.getElementById('modal-card');
  card.innerHTML = html;
  backdrop.classList.add('is-open');
  state.activeModal = true;
}

function closeModal() {
  document.getElementById('modal-backdrop').classList.remove('is-open');
  state.activeModal = false;
}

function openShortcutsModal() {
  const keys = [
    ['1 – 5', 'Switch tabs (Overview..Signal Map)'],
    ['j / k', 'Move through posts'],
    ['f', 'Toggle Board Follow auto-scroll'],
    ['p', 'Filter Board to selected author'],
    ['/', 'Focus search input'],
    ['[ / ]', 'Step Pipeline or Graph replay'],
    ['?', 'Toggle keyboard shortcuts'],
    ['Esc', 'Close modal / clear filter'],
  ];
  openModal(`
    <div class="modal-head">
      <h3 class="modal-title">Keyboard Shortcuts</h3>
      <button type="button" class="icon-btn" id="modal-close">✕</button>
    </div>
    <div class="shortcut-grid">
      ${keys.map(([k, desc]) => `<div class="shortcut-row"><span>${escapeHtml(desc)}</span><span class="kbd">${escapeHtml(k)}</span></div>`).join('')}
    </div>
  `);
  document.getElementById('modal-close').addEventListener('click', closeModal);
}

// === KEYBOARD SHORTCUTS ===
function handleKeyDown(e) {
  const tag = (e.target.tagName || '').toLowerCase();
  const inInput = tag === 'input' || tag === 'textarea' || tag === 'select';

  if (e.key === 'Escape') {
    if (state.activeModal) {
      closeModal();
    } else if (state.commsOpenDropdown) {
      state.commsOpenDropdown = null;
      renderComms();
    } else if (state.activeTab === 'comms' && (state.commsSearch || state.commsFrom !== 'all' || state.commsTo !== 'all' || state.commsSelectedSenders.length > 0 || state.commsMember !== 'all' || state.commsSector !== '*')) {
      clearCommsFilters();
      renderComms();
    }
    return;
  }

  if (inInput) return;

  if (e.key === '?') {
    e.preventDefault();
    openShortcutsModal();
    return;
  }
  const tabMap = { '1': 'overview', '2': 'comms', '3': 'members', '4': 'pipelines', '5': 'graph' };
  if (tabMap[e.key]) {
    switchTab(tabMap[e.key]);
    return;
  }
  if (e.key === '/') {
    e.preventDefault();
    const s = document.getElementById(state.activeTab === 'members' ? 'member-search' : 'comms-search');
    if (s) s.focus();
    else { switchTab('comms'); setTimeout(() => document.getElementById('comms-search')?.focus(), 20); }
    return;
  }
  if (e.key === 'f' && state.activeTab === 'comms') {
    state.commsFollow = !state.commsFollow;
    renderComms();
    showToast(`Follow ${state.commsFollow ? 'enabled' : 'paused'}`);
    return;
  }
  if (e.key === 'p' && state.activeTab === 'comms') {
    if (state.commsMember !== 'all') {
      state.commsMember = 'all';
    } else {
      const sel = state.posts.find((p) => p.seq === state.selectedCommsSeq) || state.posts[state.posts.length - 1];
      if (sel) state.commsMember = sel.sender;
    }
    renderComms();
    return;
  }
  if (e.key === 'j' || e.key === 'k') {
    const dir = e.key === 'j' ? 1 : -1;
    if (state.activeTab === 'comms') {
      const list = getFilteredCommsPosts();
      if (!list.length) return;
      const idx = list.findIndex((p) => p.seq === state.selectedCommsSeq);
      const next = idx < 0 ? 0 : Math.max(0, Math.min(list.length - 1, idx + dir));
      state.selectedCommsSeq = list[next].seq;
      renderComms();
      document.getElementById(`post-${state.selectedCommsSeq}`)?.scrollIntoView({ block: 'nearest' });
    }
    return;
  }
  if (e.key === '[' || e.key === ']') {
    const dir = e.key === ']' ? 1 : -1;
    if (state.activeTab === 'graph' && state.posts.length) {
      stopGraphPlay();
      state.graphSeq = Math.max(1, Math.min(state.posts.length, state.graphSeq + dir));
      state.graphFollowLive = state.graphSeq === state.posts.length;
      syncHeader();
      renderGraph();
    } else if (state.activeTab === 'pipelines') {
      const pipe = getActivePipeline();
      if (pipe && pipe.steps.length) {
        stopPipelinePlay();
        const next = Math.max(0, Math.min(pipe.steps.length - 1, state.pipelineStepIdx + dir));
        seekPipeline(next);
      }
    }
  }
}

function updateFloatingOldestVisibility() {
  const btn = document.getElementById('btn-comms-oldest');
  if (!btn) return;
  if (state.activeTab !== 'comms') {
    btn.classList.remove('is-visible');
    return;
  }
  const distanceFromBottom = document.documentElement.scrollHeight - (window.scrollY + window.innerHeight);
  btn.classList.toggle('is-visible', distanceFromBottom > 180 && !!document.querySelector('#comms-feed .comms-post'));
}

// === ACTIVE TAB DISPATCH ===
function renderActiveTab() {
  if (state.activeTab === 'overview') renderOverview();
  else if (state.activeTab === 'comms') renderComms();
  else if (state.activeTab === 'members') renderMembers();
  else if (state.activeTab === 'graph') renderGraph();
  else if (state.activeTab === 'pipelines') renderPipelines();
}

// === BOOT ===
async function boot() {
  document.querySelectorAll('.tab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  document.getElementById('modal-backdrop').addEventListener('click', (e) => {
    if (e.target.id === 'modal-backdrop') closeModal();
  });
  // Capture phase so filter clicks win over enclosing row/card handlers.
  document.addEventListener('click', handleCommsFilterClick, true);
  window.addEventListener('keydown', handleKeyDown);
  window.addEventListener('scroll', updateFloatingOldestVisibility, { passive: true });
  document.addEventListener('click', (e) => {
    if (state.commsOpenDropdown && !e.target.closest('[data-custom-select]')) {
      state.commsOpenDropdown = null;
      if (state.activeTab === 'comms') renderComms();
    }
  });

  await refreshState();
  state.lastSeenHeadSeq = state.status.head_seq || state.posts.length;
  connectSSE();
}

boot();
