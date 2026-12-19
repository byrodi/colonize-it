// Crisp pixel-art ant SVG generators (upright side-profile 24x18).
// Zero external dependencies; designed for crispEdges rendering on dark Colonize surfaces.

export const PALETTES = {
  general: {
    name: 'General',
    role: 'general',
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
    role: 'soldier',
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
    role: 'soldier',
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
    role: 'soldier',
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
    role: 'soldier',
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
    role: 'soldier',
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
  inspector: {
    name: 'Inspector',
    role: 'inspector',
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
  radar: {
    name: 'Radar',
    role: 'radar',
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

const SOLDIER_PALETTE_KEYS = ['engine', 'integrations', 'ui', 'emerald', 'rose'];

export const FOOD_STYLES = {
  task:   { rim: '#784c12', fill: '#f7ce5b', hi: '#fef9c3', mid: '#f59e0b' },
  review: { rim: '#0c4a6e', fill: '#38bdf8', hi: '#e0f2fe', mid: '#0ea5e9' },
  bug:    { rim: '#7f1d1d', fill: '#f43f5e', hi: '#ffe4e6', mid: '#e11d48' },
  captured:   { rim: '#065f46', fill: '#34d399', hi: '#d1fae5', mid: '#10b981' },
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

function pxRects(coords, fill) {
  return coords.map(([x, y]) => `<rect x="${x}" y="${y}" width="1" height="1" fill="${fill}"/>`).join('');
}

export function getPalette(memberId, role = '') {
  const key = String(memberId || '').toLowerCase();
  const r = String(role || '').toLowerCase();
  if (key === 'general' || r === 'general') return PALETTES.general;
  if (PALETTES[key]) return PALETTES[key];
  if (r === 'inspector' || key.startsWith('inspector')) return PALETTES.inspector;
  if (r === 'radar' || key.startsWith('radar')) return PALETTES.radar;
  if (r === 'chronicle' || key.startsWith('chronicle')) return PALETTES.integrations;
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
  const picked = SOLDIER_PALETTE_KEYS[hashMemberName(key) % SOLDIER_PALETTE_KEYS.length];
  return PALETTES[picked] || PALETTES.engine;
}

function renderFoodMorsel(foodType, ox = 0, oy = 7) {
  const f = FOOD_STYLES[foodType];
  if (!f) return '';
  const rows = [
    '.rrr.',
    'rhfmr',
    'rffmr',
    'rmmmr',
    '.rrr.',
  ];
  const map = { r: f.rim, f: f.fill, h: f.hi, m: f.mid };
  let out = `<g class="food-morsel food-${foodType}">`;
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

/**
 * Renders the crisp side-profile 24x18 chibi pixel-art ant.
 * @param {string} memberId
 * @param {object} opts
 * @param {'deployed'|'walking'|'standby'|'halted'|'idle'|'retired'} [opts.state='standby']
 * @param {'left'|'right'} [opts.facing='left']
 * @param {null|'task'|'review'|'bug'|'captured'} [opts.foodType=null]
 * @param {null|'send'} [opts.antennaSignal=null]
 * @param {number} [opts.width=56]
 * @param {number} [opts.height=42]
 * @param {boolean} [opts.showZ=true]
 * @param {string} [opts.role='']
 */
export function renderSideAntSVG(memberId, opts = {}) {
  const {
    state = 'standby',
    facing = 'left',
    foodType = null,
    antennaSignal = null,
    width = 56,
    height = 42,
    showZ = true,
    role = '',
  } = opts;

  const visualState = state === 'halted' ? 'standby' : state;
  const p = getPalette(memberId, role);
  const isCoord = String(memberId).toLowerCase() === 'general' || String(role).toLowerCase() === 'general';
  const tier = opts.tier || tiers.get(memberId);
  const skin = isCoord ? 'queen_general' : 'unit_' + (['low','medium','high'].includes(tier) ? tier : 'medium');
  const antTipCoords = [[2,3], [6,3]];
  const isSending = antennaSignal === 'send';
  let signalMarkup = '';
  if (isSending && isCoord) {
    signalMarkup = `<g class="antenna-signal signal-send">
      <g class="wave wave-1">
        ${pxRects([[0,2],[0,6]], '#ffe9a6')}
        ${pxRects([[-1,3],[-1,4],[-1,5]], '#f7ce5b')}
      </g>
      <g class="wave wave-2">
        ${pxRects([[-2,1],[-3,2],[-3,3],[-3,4],[-3,5],[-3,6],[-2,7]], '#f7ce5b')}
      </g>
    </g>`;
  } else if (isSending) {
    const sigColor = p.accent;
    const [tx, ty] = antTipCoords[0];
    signalMarkup = `
      <g class="antenna-signal signal-send">
        ${pxRects([[tx, ty], antTipCoords[1]], '#ffffff')}
        <path class="wave wave-1" d="M ${tx - 1} ${ty - 2} Q ${tx - 3} ${ty} ${tx - 1} ${ty + 2}" fill="none" stroke="${sigColor}" stroke-width="0.9" stroke-linecap="square"/>
        <path class="wave wave-2" d="M ${tx - 3} ${ty - 3.5} Q ${tx - 6} ${ty} ${tx - 3} ${ty + 3.5}" fill="none" stroke="${sigColor}" stroke-width="0.8" stroke-linecap="square"/>
      </g>`;
  }

  const zzzMarkup = showZ && tier !== 'low' && !isCoord
    ? `
      <g class="zzz zzz-1">
        ${pxRects([[15, 3], [16, 3], [17, 3], [16, 4], [15, 5], [16, 5], [17, 5]], '#9aa3b2')}
      </g>
      <g class="zzz zzz-2">
        ${pxRects([[19, 0], [20, 0], [21, 0], [20, 1], [19, 2], [20, 2], [21, 2]], '#9aa3b2')}
      </g>`
    : '';

  const foodMarkup = foodType ? renderFoodMorsel(foodType, 11, 4) : '';
  const flip = facing === 'right' ? 'translate(18 0) scale(-1 1)' : '';
  const attack = visualState === 'deployed' ? ' is-attacking' : '';
  return `<svg class="px ant-sprite ant-side ant-state-${visualState}${attack}${isSending ? ' has-signal' : ''}" xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="-8 -2 34 21" aria-label="${escAttr(memberId)} ant (${escAttr(visualState)})">
    <g transform="${flip}">
      <g class="ant-body-rig">
        <image href="./assets/chibi_${skin}.svg" x="-5" y="-1" width="31" height="19"/>
        ${renderSword(isCoord)}
        ${signalMarkup}${foodMarkup}
      </g>
    </g>
    ${zzzMarkup}
  </svg>`;
}

// Local origin at the grip. Rotate the blade and guard together around the front leg.
function renderSword(queen) {
  return `<g transform="translate(1 13)">
    <path fill="#482c25" d="M0 -1H5V1H0Z"/>
    <path fill="#ffca59" d="M0 -1H3V0H0Z"/>
    <g class="sword" transform="rotate(-36)">
      <path fill="#24354c" d="M-1 2V-2H-2V-10H-1V-12H1V-10H2V-2H1V2Z"/>
      <path fill="${queen ? '#ffc03f' : '#89cafa'}" d="M-1.5 -3V-10H-.5V-12H.5V-10H1.5V-3Z"/>
      <path fill="#fffdf0" d="M-1.5 -3V-10H-.5V-12H.5V-3Z"/>
      <path fill="#f3a332" d="M-3 -3H3V-1H-3ZM-1 1H1V2H-1Z"/>
      <path fill="#fff188" d="M-3 -3H3V-2H-3Z"/>
      <path fill="#b53a32" d="M-1 -3H1V-1H-1Z"/>
    </g>
    <path class="blade-trail" fill="#c6f4ff" d="M-13 0Q-13 -8 -5 -12Q-11 -7 -11 0Z"/>
    <path class="blade-sparks" fill="#ffe575" d="M-16 -2H-14V0H-16ZM-14 -5H-13V-3H-14ZM-14 2H-12V4H-14ZM-18 1H-16V2H-18Z"/>
  </g>`;
}

/**
 * Rounded square avatar tile with grid chamber motif, status dot, and Zzz.
 */
export function renderAvatarTile(memberId, opts = {}) {
  const {
    state = 'standby',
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
        ${renderSideAntSVG(ids[0], { state: 'deployed', width: aw, height: ah, showZ: false })}
        ${renderSideAntSVG(ids[1], { state: 'deployed', width: aw, height: ah, showZ: false })}
        ${renderSideAntSVG(ids[2], { state: 'deployed', width: aw, height: ah, showZ: false })}
      </div>
    </div>`;
  }

  const p = getPalette(memberId, role);
  const w = Math.round(size * 0.94);
  const h = Math.round(size * 0.72);
  const dotHtml =
    showStatusDot && state === 'deployed'
      ? '<span class="tile-status-dot is-deployed" title="Deployed"></span>'
      : showStatusDot && state === 'retired'
        ? '<span class="tile-status-dot is-retired" title="Retired"></span>'
        : '';

  const selCls = selected ? ' is-selected' : '';
  const sigCls = antennaSignal ? ' has-signal' : '';
  return `<div class="avatar-tile${selCls}${sigCls}" style="width:${size}px;height:${size}px;--tile-bg:${p.tileBg};--tile-line:${p.tileLine};--tile-accent:${p.accent};">
    ${renderSideAntSVG(memberId, { state, width: w, height: h, antennaSignal, showZ: true, role })}
    ${dotHtml}
  </div>`;
}

/**
 * Tiny pill badge icon for Running rows.
 */
export function renderAntPill(memberId, state = 'deployed', role = '') {
  const p = getPalette(memberId, role);
  return `<span class="soldier-pill" style="background:${p.badgeBg};border-color:${p.tileLine};color:${p.accent};">
    ${renderSideAntSVG(memberId, { state, width: 20, height: 15, showZ: false, role })}
    <span>${escAttr(memberId)}</span>
  </span>`;
}
let tiers = new Map();
export function setArmy(members) {
  tiers = new Map(members.map(m => [m.name, m.tier]));
}
export function renderTierBadge(tier) {
  const name = ['low','medium','high'].includes(tier) ? tier : 'medium';
  return '<b class="rank '+name+'">'+(name === 'medium' ? 'MED' : name.toUpperCase())+'</b>';
}
// Stepped earth layers, loose grains and a recessed tunnel.
export function renderAnthillSVG(hq=false) {
  const scale = hq ? 'translate(-8 -4) scale(1.9)' : 'translate(-2 -2)';
  return `<g transform="${scale}" fill="currentColor">
    <path fill="#09191c" d="M-2 30H62V34H-2Z"/>
    <path d="M0 32V28H5V24H10V19H14V14H18V9H23V5H36V9H41V14H46V20H51V24H55V28H60V32Z"/>
    <path fill="#071624" opacity=".38" d="M0 32V30H9V26H14V21H21V18H28V15H36V11H33V5H36V9H41V14H46V20H51V24H55V28H60V32Z"/>
    <path fill="#071624" opacity=".38" d="M35 32V26H42V23H46V20H51V24H55V28H60V32ZM16 25H20V27H16ZM25 14H29V16H25ZM8 29H12V31H8Z"/>
    <path fill="#fff5c9" opacity=".58" d="M5 24H10V26H5ZM10 19H14V21H10ZM14 14H18V16H14ZM18 9H23V11H18ZM23 5H33V7H23ZM20 16H23V18H20ZM30 10H32V12H30Z"/>
    <path fill="#0a1419" d="M22 32V24H25V21H28V19H33V21H36V24H38V32Z"/>
    <path d="M23 32V25H25V22H28V24H27V26H26V32ZM34 14H37V16H34ZM43 22H46V24H43ZM49 28H53V30H49Z"/>
    <path fill="#ffd582" d="M28 32V30H33V32Z"/>
  </g>`;
}
export const renderFlagSVG = () => '<path fill="#cfeae4" d="M0 6V-21H3V6Z"/><path fill="#58e69f" d="M3 -21H25V-18H32V-8H17V-11H3Z"/>';
export const renderFlareSVG = () => '<path fill="#ff5c51" d="M0 4V-7H4V-16H8V-10H13V4Z"/><path fill="#ffe787" d="M4 4V-4H9V4Z"/><path fill="#ac7775" d="M3 -18V-22H9V-18ZM8 -26V-32H17V-26Z"><animateTransform attributeName="transform" type="translate" values="0 0;5 -10" dur="1.5s" repeatCount="indefinite"/></path>';
