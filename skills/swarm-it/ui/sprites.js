// Crisp pixel-art construction crew SVG generators.
// Zero external dependencies; designed for crispEdges rendering on dark Swarm It surfaces.

export const PALETTES = {
  coordinator: {
    name: 'Coordinator',
    role: 'coordinator',
    accent: '#f7ce5b',
    badgeBg: 'rgba(247, 206, 91, 0.14)',
    tileBg: '#1c1816',
    tileLine: 'rgba(247, 206, 91, 0.16)',
    O: '#3b141a',
    R: '#8a2b2b',
    L: '#ffcfb0',
    H: '#e47c54',
    B: '#b14330',
    D: '#822826',
    S: '#551a1f',
    '@': '#221116',
    W: '#FFFFFF',
    p: 'rgba(255,128,150,0.42)',
    P: 'rgba(255,128,150,0.65)',
    C: '#FFE9A6',
    G: '#F7CE5B',
    c: '#C98A2B',
    g: '#E4566A',
    K: '#ffe57f',
    A: '#6a2626',
    legF: '#3b141a',
    legB: '#6a2626',
  },
  engine: {
    name: 'Engine',
    role: 'worker',
    accent: '#60a5fa',
    badgeBg: 'rgba(59, 130, 246, 0.16)',
    tileBg: '#131826',
    tileLine: 'rgba(96, 165, 250, 0.18)',
    O: '#172554',
    R: '#1d4ed8',
    L: '#dbeafe',
    H: '#60a5fa',
    B: '#2563eb',
    D: '#1e40af',
    S: '#1e3a8a',
    '@': '#0f172a',
    W: '#FFFFFF',
    p: 'rgba(147,197,253,0.42)',
    P: 'rgba(147,197,253,0.65)',
    K: '#93c5fd',
    A: '#1e3a8a',
    legF: '#172554',
    legB: '#1e40af',
  },
  integrations: {
    name: 'Integrations',
    role: 'worker',
    accent: '#c084fc',
    badgeBg: 'rgba(168, 85, 247, 0.16)',
    tileBg: '#1c1426',
    tileLine: 'rgba(192, 132, 252, 0.18)',
    O: '#2e1065',
    R: '#6b21a8',
    L: '#f3e8ff',
    H: '#c084fc',
    B: '#7e22ce',
    D: '#581c87',
    S: '#3b0764',
    '@': '#1e0b3d',
    W: '#FFFFFF',
    p: 'rgba(244,114,182,0.38)',
    P: 'rgba(244,114,182,0.6)',
    K: '#e9d5ff',
    A: '#581c87',
    legF: '#2e1065',
    legB: '#581c87',
  },
  ui: {
    name: 'UI',
    role: 'worker',
    accent: '#fb923c',
    badgeBg: 'rgba(251, 146, 60, 0.16)',
    tileBg: '#221714',
    tileLine: 'rgba(251, 146, 60, 0.18)',
    O: '#451c1e',
    R: '#9a3412',
    L: '#ffedd5',
    H: '#fb923c',
    B: '#c2410c',
    D: '#9a3412',
    S: '#6a2315',
    '@': '#221116',
    W: '#FFFFFF',
    p: 'rgba(255,128,150,0.42)',
    P: 'rgba(255,128,150,0.65)',
    K: '#fdba74',
    A: '#7c2d12',
    legF: '#451c1e',
    legB: '#7c2d12',
  },
  emerald: {
    name: 'Emerald',
    role: 'worker',
    accent: '#34d399',
    badgeBg: 'rgba(52, 211, 153, 0.15)',
    tileBg: '#101f1b',
    tileLine: 'rgba(52, 211, 153, 0.18)',
    O: '#064e3b',
    R: '#047857',
    L: '#d1fae5',
    H: '#34d399',
    B: '#059669',
    D: '#065f46',
    S: '#064e3b',
    '@': '#052e23',
    W: '#FFFFFF',
    p: 'rgba(110,231,183,0.36)',
    P: 'rgba(110,231,183,0.58)',
    K: '#6ee7b7',
    A: '#065f46',
    legF: '#064e3b',
    legB: '#047857',
  },
  rose: {
    name: 'Rose',
    role: 'worker',
    accent: '#fb7185',
    badgeBg: 'rgba(244, 63, 94, 0.15)',
    tileBg: '#221319',
    tileLine: 'rgba(251, 113, 133, 0.18)',
    O: '#4c0519',
    R: '#9f1239',
    L: '#ffe4e6',
    H: '#fb7185',
    B: '#e11d48',
    D: '#881337',
    S: '#4c0519',
    '@': '#2b0410',
    W: '#FFFFFF',
    p: 'rgba(253,164,175,0.42)',
    P: 'rgba(253,164,175,0.65)',
    K: '#fda4af',
    A: '#881337',
    legF: '#4c0519',
    legB: '#9f1239',
  },
  reviewer: {
    name: 'Reviewer',
    role: 'reviewer',
    accent: '#38bdf8',
    badgeBg: 'rgba(56, 189, 248, 0.14)',
    tileBg: '#121c26',
    tileLine: 'rgba(56, 189, 248, 0.18)',
    O: '#0f172a',
    R: '#075985',
    L: '#e0f2fe',
    H: '#38bdf8',
    B: '#0369a1',
    D: '#0c4a6e',
    S: '#16283e',
    '@': '#0b1220',
    W: '#FFFFFF',
    p: 'rgba(110,231,183,0.32)',
    P: 'rgba(110,231,183,0.52)',
    K: '#6ee7b7',
    A: '#0c4a6e',
    legF: '#0f172a',
    legB: '#1e3a5f',
  },
  monitor: {
    name: 'Monitor',
    role: 'monitor',
    accent: '#f8d46b',
    badgeBg: 'rgba(248, 212, 107, 0.14)',
    tileBg: '#1f1b13',
    tileLine: 'rgba(248, 212, 107, 0.18)',
    O: '#451c1e',
    R: '#9a541a',
    L: '#fef5cd',
    H: '#f8d46b',
    B: '#d99a2c',
    D: '#a96b1f',
    S: '#6f4017',
    '@': '#221116',
    W: '#FFFFFF',
    p: 'rgba(255,128,150,0.38)',
    P: 'rgba(255,128,150,0.6)',
    K: '#fde047',
    A: '#754316',
    legF: '#451c1e',
    legB: '#754316',
  },
};

const WORKER_PALETTE_KEYS = ['engine', 'integrations', 'ui', 'emerald', 'rose'];

export const FOOD_STYLES = {
  task:   { rim: '#784c12', fill: '#f7ce5b', hi: '#fef9c3', mid: '#f59e0b' },
  review: { rim: '#0c4a6e', fill: '#38bdf8', hi: '#e0f2fe', mid: '#0ea5e9' },
  bug:    { rim: '#7f1d1d', fill: '#f43f5e', hi: '#ffe4e6', mid: '#e11d48' },
  done:   { rim: '#065f46', fill: '#34d399', hi: '#d1fae5', mid: '#10b981' },
};

function escAttr(str) {
  return String(str ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

function hashMemberName(name) {
  let h = 2166136261;
  const s = String(name || '');
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h);
}

export function getPalette(memberId, role = '') {
  const key = String(memberId || '').toLowerCase();
  const r = String(role || '').toLowerCase();
  if (key === 'coordinator' || r === 'coordinator') return PALETTES.coordinator;
  if (r === 'reviewer' || (!r && /^reviewer(?:[-_]|$)/.test(key))) return PALETTES.reviewer;
  if (r === 'monitor' || (!r && /^monitor(?:[-_]|$)/.test(key))) return PALETTES.monitor;
  if (r === 'reporter' || (!r && /^reporter(?:[-_]|$)/.test(key))) return PALETTES.integrations;
  if (PALETTES[key]) return PALETTES[key];
  if (key.includes('math') || key.includes('core') || key.includes('engine') || key.includes('api') || key.includes('backend')) {
    return PALETTES.engine;
  }
  if (key.includes('text') || key.includes('integ') || key.includes('sync') || key.includes('doc')) {
    return PALETTES.integrations;
  }
  if (key.includes('ui') || key.includes('front') || key.includes('web') || key.includes('css')) {
    return PALETTES.ui;
  }
  if (key.includes('test') || key.includes('qa') || key.includes('audit') || key.includes('check')) {
    return PALETTES.emerald;
  }
  const picked = WORKER_PALETTE_KEYS[hashMemberName(key) % WORKER_PALETTE_KEYS.length];
  return PALETTES[picked] || PALETTES.engine;
}

function renderParcel(foodType, ox = 0, oy = 7) {
  const f = FOOD_STYLES[foodType];
  if (!f) return '';
  const rows = [
    'rrrrr',
    'rhhhr',
    'rfmfr',
    'rfffr',
    'rrrrr',
  ];
  const map = { r: f.rim, f: f.fill, h: f.hi, m: f.mid };
  let out = `<g class="parcel food-${foodType}">`;
  for (let y = 0; y < rows.length; y++) {
    for (let x = 0; x < rows[y].length; x++) {
      const ch = rows[y][x];
      if (ch !== '.') {
        out += `<rect x="${ox + x}" y="${oy + y}" width="1" height="1" fill="${map[ch]}"/>`;
      }
    }
  }
  return out + '</g>';
}

// Tools float in front of the ants. Leave room for the large mandibles and the full swing.
const tools = {
  low: `<path fill="#55321e" d="M-1 -5H2V-2H1V4H-1V-2H-2V-5Z"/>
    <path fill="#f3bc61" d="M-1 -4H1V-3H-1ZM-1 -2H0V4H-1Z"/>
    <path fill="#273443" d="M-3 2H3V5H2V6H1V7H-1V6H-2V5H-3Z"/>
    <path fill="#9bbac6" d="M-2 3H2V5H1V6H-1V5H-2Z"/><path fill="#effaff" d="M-2 3H-1V5H-2Z"/>`,
  medium: `<path fill="#603d24" d="M-1 -7H1V3H-1Z"/><path fill="#ffc375" d="M-1 -5H0V2H-1Z"/>
    <path fill="#213143" d="M-4 -9H2V-8H4V-6H2V-5H-4Z"/>
    <path fill="#9cb5c8" d="M-3 -8H2V-7H3V-6H-3Z"/><path fill="#f4fbff" d="M-3 -8H1V-7H-3Z"/>`,
  high: `<path fill="#4d2d23" d="M-1 -8H1V2.5H-1Z"/><path fill="#f4a442" d="M-1 -5H0V2H-1Z"/>
    <path fill="#243042" d="M-5 -10H5V-5H-5Z"/><path fill="#70879e" d="M-4 -9H4V-6H-4Z"/>
    <path fill="#c6dce5" d="M-4 -9H4V-8H-4Z"/><path fill="#ffc25b" d="M-1 -10H1V-5H-1Z"/>`,
};
tools.coordinator = tools.medium;

let memberProfiles = new Map();
function getWorkerSkin(memberId, role, tier) {
  const profile = memberProfiles.get(String(memberId).toLowerCase());
  if (memberId === 'coordinator' || (role || profile?.role) === 'coordinator') return 'coordinator';
  const level = tier || profile?.tier;
  return ['low','medium','high'].includes(level) ? level : 'medium';
}

function renderWorkerTool(skin) {
  const angle = skin === 'low' ? 34 : -36;
  const x = skin === 'low' ? -3.6 : skin === 'high' ? -5.7 : -2.2;
  return `<g transform="translate(${x} 11)">
    <g class="worker-tool worker-tool-${skin}" style="--work-angle:${angle}deg" transform="rotate(${angle})">${tools[skin]}</g>
  </g>`;
}

/** Renders the construction crew at rest, walking, communicating or working. */
export function renderSideAntSVG(memberId, opts = {}) {
  const {
    state = memberProfiles.get(String(memberId).toLowerCase())?.state || 'waiting',
    facing = 'left',
    foodType = null,
    antennaSignal = null,
    width = 56,
    height = 42,
    role = '',
    tier,
  } = opts;
  const visualState = ['working', 'walking', 'handoff', 'stopped', 'removed'].includes(state) ? state : 'waiting';
  const skin = getWorkerSkin(memberId, role, tier);
  const profileRole = role || memberProfiles.get(String(memberId || '').toLowerCase())?.role || '';
  const p = getPalette(memberId, profileRole);
  const isSending = antennaSignal === 'send';
  const isWorking = visualState === 'working';
  const flip = facing === 'right' ? 'translate(7 0) scale(-1 1)' : '';
  const signalMarkup = isSending ? `<g class="antenna-signal signal-send" transform="translate(2 3)" fill="none" stroke="${p.accent}" stroke-width=".8">
    <path class="wave wave-1" d="M0 -1Q-2 1 0 3"/><path class="wave wave-2" d="M-2 -2Q-5 1 -2 4"/>
    <path fill="#ffffff" stroke="none" d="M2 0H3V1H2Z"/>
  </g>` : '';
  const sleeping = visualState === 'waiting' && !antennaSignal;
  const eyelid = {low:'#34d399', medium:'#60a5fa', high:'#fb923c', coordinator:'#e47c54'};
  const closedEye = sleeping ? `<path fill="${eyelid[skin]}" d="M4 9h2v1H4Z"/><path fill="#101620" d="M3 10h3v1H3Z"/>` : '';
  // Keep the letters upright when facing right and clear of the low tier's wings.
  const sleepX = skin === 'low' ? -13 : 16;
  const x = facing === 'right' ? 7 - sleepX - 7 : sleepX;
  const zzzMarkup = sleeping ? `<g transform="translate(${x} 0)" fill="#9aa3b2">
    <path class="zzz zzz-1" d="M0 3h3v1H2v1h1v1H0V5h1V4H0Z"/>
    <path class="zzz zzz-2" d="M4 0h3v1H6v1h1v1H4V2h1V1H4Z"/>
  </g>` : '';
  const suppliesMarkup = foodType ? renderParcel(foodType, 12, 3) : '';
  const workParticles = isWorking && ['low', 'medium', 'high'].includes(skin)
    ? `<g class="worker-dust" fill="#e8b77c" opacity="0"><path d="M-12 16h2v1h-2zM-16 18h2v1h-2zM-18 15h1v1h-1z"/></g>` : '';
  return `<svg class="px ant-sprite ant-side ant-state-${visualState}${isWorking ? ' is-working' : ''}${isSending ? ' has-signal' : ''}" xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="-19 -2 45 22" aria-label="${escAttr(memberId)} worker ant (${escAttr(visualState)})">
    <g transform="${flip}">
      <g class="ant-body-rig">
        <image href="./assets/worker_${skin}.svg" x="-5" y="-1" width="31" height="19"/>
        ${closedEye}${renderWorkerTool(skin)}${signalMarkup}${suppliesMarkup}
      </g>
      ${workParticles}
    </g>
    ${zzzMarkup}
  </svg>`;
}

/**
 * Rounded square avatar tile with crew status and Zzz.
 */
export function renderAvatarTile(memberId, opts = {}) {
  const {
    state = 'waiting',
    size = 44,
    selected = false,
    showStatusDot = true,
    antennaSignal = null,
    isAll = false,
    role = '',
    trioIds = ['engine', 'integrations', 'ui'],
  } = opts;

  if (isAll) {
    const cls = selected ? 'avatar-tile avatar-tile-all is-selected' : 'avatar-tile avatar-tile-all';
    const ids = trioIds.length >= 3 ? trioIds.slice(0, 3) : [...trioIds, 'engine', 'integrations', 'ui'].slice(0, 3);
    const aw = Math.round(size * 0.56);
    const ah = Math.round(size * 0.44);
    return `<div class="${cls}" style="width:${size}px;height:${size}px;">
      <div class="all-trio">
        ${renderSideAntSVG(ids[0], { width: aw, height: ah })}
        ${renderSideAntSVG(ids[1], { width: aw, height: ah })}
        ${renderSideAntSVG(ids[2], { width: aw, height: ah })}
      </div>
    </div>`;
  }

  const p = getPalette(memberId, role);
  const w = Math.round(size * 0.94);
  const h = Math.round(size * 0.72);
  const dotHtml =
    showStatusDot && state === 'working'
      ? '<span class="tile-status-dot is-working" title="Working"></span>'
      : showStatusDot && state === 'removed'
        ? '<span class="tile-status-dot is-removed" title="Removed"></span>'
        : '';

  const selCls = selected ? ' is-selected' : '';
  const sigCls = antennaSignal ? ' has-signal' : '';
  return `<div class="avatar-tile${selCls}${sigCls}" style="width:${size}px;height:${size}px;--tile-bg:${p.tileBg};--tile-line:${p.tileLine};--tile-accent:${p.accent};">
    ${renderSideAntSVG(memberId, { state, width: w, height: h, antennaSignal, role })}
    ${dotHtml}
  </div>`;
}

/**
 * Tiny worker badge icon for running rows.
 */
export function renderAntPill(memberId, state = 'working', role = '') {
  const p = getPalette(memberId, role);
  return `<span class="worker-pill" style="background:${p.badgeBg};border-color:${p.tileLine};color:${p.accent};">
    ${renderSideAntSVG(memberId, { state, width: 20, height: 15, role })}
    <span>${escAttr(memberId)}</span>
  </span>`;
}
export function setCrew(members) {
  memberProfiles = new Map(members.map(member => [String(member.name).toLowerCase(), member]));
}
export function renderTierBadge(tier) {
  const name = ['auto','low','medium','high'].includes(tier) ? tier : 'medium';
  return '<b class="rank '+name+'">'+(name === 'medium' ? 'MED' : name.toUpperCase())+'</b>';
}
