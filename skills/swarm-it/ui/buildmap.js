import {renderSideAntSVG} from './sprites.js';

const colors = {'Not Started':'#c6d9ed', Waiting:'var(--waiting)', 'In Progress':'var(--blue)', Done:'#66e5aa', Blocked:'#ff8173'};
const rowHeight = 206;

export function groupStatus(statuses) {
  if (statuses.includes('Blocked')) return 'Blocked';
  if (statuses.length && statuses.every(s=>s==='Done')) return 'Done';
  if (statuses.includes('In Progress') || statuses.includes('Done')) return 'In Progress';
  return statuses.includes('Waiting') ? 'Waiting' : 'Not Started';
}

function terrain(w,h) {
  // A fixed seed keeps the forest still across live updates.
  let seed = 41;
  const random = n => Math.floor(((seed = seed * 16807 % 2147483647) / 2147483647) * n);
  let ground = '', trees = '', river = 'M610 -24', bridges = '';
  for (let i=0; i<h*w/1000; i++) {
    const x=random(w), y=random(h);
    ground += `<path fill="${i%2?'#203b36':'#132d2b'}" d="M${x} ${y}h12v3h-12z"/>`;
    if (i%2 || Math.abs(x-610)<54) continue;
    const shade = ['#214b40','#29584a','#1c4037'][random(3)];
    trees += `<use href="#map-pine" x="${x}" y="${y}" color="${shade}"/>`;
  }
  for (let y=0; y<h; y+=rowHeight) {
    river += ` V${y+8}l-24 24v24l24 24v30l18 18v12l-18 18`;
    bridges += `<g transform="translate(610 ${y+103})">
      <path d="M-25 -9H25V9H-25Z" fill="#382f29"/>
      <path d="M-23 0H25" stroke="#836544" stroke-width="16" stroke-dasharray="5 2"/>
      <path d="M-26 -7H26M-26 7H26" stroke="#bea276" stroke-width="2"/>
    </g>`;
  }
  return `<defs>
    <g id="map-pine">
      <path fill="#102423" d="M-10 3H10V7H-10ZM-2 0H2V5H-2Z"/>
      <path fill="currentColor" d="M-9 2V-2H-6V-6H-4V-10H-2V-15H2V-10H4V-6H6V-2H9V2Z"/>
      <path fill="#091e23" opacity=".45" d="M0 -12H2V-8H4V-4H6V0H9V3H0Z"/>
    </g>
    <radialGradient id="clearing"><stop stop-color="#122323"/><stop offset=".6" stop-color="#122323" stop-opacity=".94"/><stop offset="1" stop-color="#122323" stop-opacity="0"/></radialGradient>
    <radialGradient id="mist"><stop stop-color="#bad0e6" stop-opacity=".85"/><stop offset=".6" stop-color="#8ba1bc" stop-opacity=".68"/><stop offset="1" stop-color="#8199b7" stop-opacity="0"/></radialGradient>
  </defs>
  <rect width="100%" height="100%" fill="#19332f"/>${ground}${trees}
  <g fill="none" stroke-linejoin="bevel">
    <path d="${river}V${h}" stroke="#0f2126" stroke-width="38"/>
    <path d="${river}V${h}" stroke="#245367" stroke-width="28"/>
    <path d="${river}V${h}" stroke="#38788a" stroke-dasharray="10 19" stroke-width="3"/>
  </g>${bridges}`;
}

// Add a column, then a row. Appending assignments never relocates earlier sectors.
function cell(i) {
  if (i < 4) return [i%2, Math.floor(i/2)];
  const side = Math.floor(Math.sqrt(i));
  const offset = i-side*side;
  return offset < side ? [side,offset] : [offset-side,side];
}

function sight({s,x,y}) {
  if (s.status === 'Not Started') return '';
  // Only the explored area responds to partial task progress.
  const progress = s.totalCount ? Math.min(1, (s.builtCount + (s.reviewCount || 0)/2) / s.totalCount) : 0;
  return `    <g transform="translate(${x} ${y+8})">
      <ellipse rx="${210+64*progress}" ry="${115+45*progress}" fill="url(#scouted)"/>
    </g>`;
}

function fog(w,h,mid,clearings) {
  // One visibility mask for the whole field. Unexplored terrain continues past the last target.
  return `<defs>
    <radialGradient id="scouted">
      <stop offset=".52" stop-color="black"/>
      <stop offset=".72" stop-color="black" stop-opacity=".85"/>
      <stop offset="1" stop-color="black" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="frontier" gradientUnits="userSpaceOnUse" x1="120" x2="300">
      <stop stop-color="black"/><stop offset="1" stop-color="white"/>
    </linearGradient>
    <linearGradient id="haze" x2="1" y2=".35">
      <stop stop-color="#526a82"/><stop offset="1" stop-color="#202f48"/>
    </linearGradient>
    <filter id="soft-edge" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="9"/>
    </filter>
    <mask id="visibility" maskUnits="userSpaceOnUse" x="0" y="0" width="${w}" height="${h}">
      <rect width="100%" height="100%" fill="url(#frontier)"/>
      <ellipse cx="113" cy="${mid}" rx="235" ry="187" fill="url(#scouted)"/>
      <g filter="url(#soft-edge)">${clearings}</g>
    </mask>
  </defs>
  <g class="map-fog" mask="url(#visibility)" pointer-events="none">
    <rect width="100%" height="100%" fill="url(#haze)" opacity=".96"/>
    ${[0,1,2].map(layer=>{
      const cols = Math.ceil(w/110)+2;
      const banks = Array.from({length:cols*(Math.ceil(h/112)+1)},(_,i)=>{
        const k = i+layer*173;
        const x = (i%cols)*110-48+Math.round(46*Math.sin(k*17));
        const y = Math.floor(i/cols)*112+Math.round(45*Math.cos(k*11))+layer*19;
        return `<ellipse cx="${x}" cy="${y}" rx="${83+k%5*21}" ry="${38+k%7*7}" fill="url(#mist)" opacity="${.15+(k%4)*.06}"/>`;
      }).join('');
      return `<g class="mist-bank" style="animation-delay:-${layer*5}s">${banks}</g>`;
    }).join('')}
  </g>`;
}

// The same pixel silhouette is tinted by the status on each <use>.
// Keep the original design coordinates and anchor the entrance at ground level.
const hillArt = `<defs>
  <g id="hill-art" transform="scale(.092) translate(-782 -782)">
    <path fill="#08191c" opacity=".8" d="M183 755H1421V770H1397V786H1315V794H1266V806H368V801H218V788H183Z"/>
    <path fill="currentColor" d="M144 769V748H158V733H172V717H194V704H218V691H257V677H272V661H283V644H287V628H315V612H330V594H369V580H396V564H411V546H422V531H433V516H446V487H460V471H483V453H519V438H537V422H549V405H562V388H575V373H601V359H615V344H622V328H638V309H651V296H658V284H686V267H702V252H742V240H780V226H867V240H891V252H913V267H928V284H950V296H964V309H989V328H1002V344H1015V373H1028V388H1054V405H1068V438H1091V453H1105V471H1138V487H1151V515H1163V544H1176V564H1190V580H1220V612H1232V628H1277V645H1291V661H1304V677H1316V691H1349V717H1361V733H1384V754H1315V769H1223V782H1028V769H708V782H218V769Z"/>
    <g fill="#05272b" opacity=".43">
      <path d="M144 769V748H158V733H172V749H183V769H195V755H207V749H218V735H257V717H276V710H326V704H349V692H370V677H384V661H420V645H481V628H511V612H537V594H562V580H575V562H588V544H600V530H615V515H650V501H700V515H743V501H756V486H769V471H780V438H811V422H827V405H867V388H913V373H965V359H951V344H913V328H841V309H854V296H867V280H879V267H928V284H950V296H964V309H989V328H1002V344H1015V373H1028V388H1054V405H1068V438H1028V422H1015V405H1002V388H977V373H965V388H977V405H1002V422H1015V453H1066V471H1079V487H1092V493H1125V500H1138V487H1151V515H1163V544H1176V564H1190V580H1220V612H1232V628H1208V640H1219V645H1266V677H1316V691H1349V717H1361V733H1384V754H1315V769H1223V782H1028V769H708V782H447V769H460V755H472V749H496V734H537V704H549V692H575V677H588V662H602V645H708V628H743V612H756V597H779V579H789V562H800V545H830V531H842V515H855V501H868V486H880V471H914V460H902V453H855V471H829V479H817V486H801V501H770V515H743V530H686V545H664V563H627V580H601V594H588V612H574V628H562V645H549V661H524V677H498V692H396V704H381V717H338V734H325V755H304V782H218V769Z"/>
    </g>
    <path fill="#06242a" opacity=".46" d="M563 782V769H575V754H588V748H625V734H669V717H707V735H756V769H708V782ZM756 769V689H778V645H793V628H811V612H829V594H867V562H891V545H981V562H1015V579H1029V594H1042V599H1068V612H1091V628H1137V625H1127V612H1116V600H1103V579H1068V564H1056V545H1042V531H1029V515H1003V501H990V486H965V472H928V453H953V438H965V423H989V438H1015V453H1066V471H1079V487H1092V493H1125V500H1138V487H1151V515H1163V544H1176V564H1190V580H1220V612H1232V628H1208V640H1219V645H1266V677H1316V691H1349V717H1361V733H1384V754H1315V769H1223V782H1028V769Z M1068 704V717H1080V735H1119V734H1172V717H1220V735H1266V717H1254V704H1243V691H1216V677H1156V691H1127V704H1119V717H1103V712H1091V704Z M940 328H976V344H1015V373H1028V388H1054V405H1068V438H1028V422H1015V405H1002V388H990V373H976V359H951V344H940Z" fill-rule="evenodd"/>
    <path fill="#fffdd5" opacity=".58" d="M780 226H854V240H842V252H829V266H780V284H731V295H708V309H676V328H655V344H639V373H664V359H677V344H698V328H720V344H713V359H708V373H697V388H676V405H654V422H626V438H563V453H537V472H511V487H484V501H460V471H483V453H519V438H537V422H549V405H562V388H575V373H601V359H615V344H622V328H638V309H651V296H658V284H686V267H702V252H742V240H780Z
      M742 344V328H755V309H780V296H803V309H788V328H769V344Z M470 545V531H481V515H496V501H521V515H511V531H496V545Z M537 515V487H550V471H588V460H602V471H591V486H575V501H562V515Z
      M287 645V628H315V612H330V594H381V612H357V628H329V645H312V661H299V645Z M326 677V661H337V645H365V661H351V677Z M379 645V628H392V612H420V628H407V645Z M361 754V735H381V717H396V693H447V704H460V717H422V734H397V748H383V754Z
      M641 628V612H655V594H673V580H697V594H685V610H670V628Z M695 628V612H708V595H735V612H721V628Z"/>
    <path fill="#0a1a1d" d="M756 782V689H768V677H778V645H793V628H811V612H829V594H867V580H928V594H940V609H965V613H976V628H989V645H1001V661H1015V703H1028V782Z"/>
  </g>
  <clipPath id="hill-base">
    <path d="M-60 15H-36V12H-24V9H-10V12H4V10H20V13H38V16H60V29H-60Z"/>
  </clipPath>
  <clipPath id="hill-partial">
    <path d="M-60 5H-32V2H-20V-2H-11V-4H0V-1H12V1H23V3H34V5H60V29H-60Z"/>
  </clipPath>
  <g id="hill-frame" fill="none" stroke-linejoin="bevel">
    <path stroke="#091b1f" stroke-width="5" d="M-56 25H56"/>
    <path stroke="#98613c" stroke-width="3" d="M-36 22V10L-17 22V-6L2 10V-23L21 -6V22L39 10V22M-15 -6L3 -21M-17 10L0 -5M5 -5L21 10M-36 22L-17 9M21 10L39 22"/>
    <path stroke="#e4ab67" stroke-width="4" d="M-53 23L-18 -6L1 -24H8L52 23M-40 9H40M-23 -6H26M-56 22H56"/>
    <path stroke="#ffe0a2" stroke-width="2" d="M-41 7H40M-23 -8H26M-55 20H55M-17 -10L1 -26H9"/>
  </g>
</defs>`;

const crane = `<g class="site-crane" transform="translate(0 26) scale(1.5)" fill="none" stroke="#ab652a" stroke-width="2">
    <path d="M22 -8V-51H30V-8M22 -11L30 -19L22 -27L30 -35L22 -43L30 -51"/>
    <path stroke="#ffa936" d="M22 -8V-51M30 -8V-51M-25 -50L-20 -55H37V-50Z"/>
    <path stroke="#edb65f" stroke-width="1.5" d="M-17 -50l5 -5 5 5 5 -5 5 5 5 -5 5 5 5 -5M-10 -55L23 -63L34 -55"/>
    <path stroke="#ffe096" d="M-20 -55H37M23 -63V-55"/>
    <g stroke="none">
      <path fill="#f3a133" d="M16 -55H28V-43H16Z"/>
      <path fill="#234457" d="M17 -53H24V-47H17Z"/>
      <path fill="#ade7f0" d="M17 -53H23V-51H20V-49H17Z"/>
      <path fill="#617580" d="M31 -54H39V-46H31ZM-21 -52H-14V-48H-21Z"/>
      <path fill="#c6d9db" d="M31 -54H39V-52H31ZM-21 -52H-14V-50H-21Z"/>
      <path fill="#ff8062" d="M21 -65H25V-62H21Z"/>
    </g>
    <g transform="translate(-20 -49)">
      <path stroke="#d7ddc9" stroke-width="1.5" d="M0 0V17"/>
      <g transform="translate(0 17)" stroke="none">
        <path stroke="#d7ddc9" stroke-width="1.5" d="M-5 4L0 0L5 4"/>
        <path fill="#f3ab43" d="M-6 3H6V7H4V10H-4V7H-6Z"/>
        <path fill="#603b27" d="M-4 5H5V7H3V9H-3V7H-4Z"/>
        <path fill="#ffebae" d="M-6 3H6V5H-6Z"/>
      </g>
    </g>
  </g>`;

const scaffold = `<g class="scaffold" transform="translate(31 22) scale(1.5)">
  <path fill="none" stroke="#be8754" stroke-width="2" d="M1 0L14 -10L1 -20M14 0L1 -10L14 -20"/>
  <path fill="#895435" d="M-1 0V-22H2V0ZM13 0V-22H16V0ZM-3 -8V-11H18V-8ZM-3 -18V-21H18V-18Z"/>
  <path fill="#ffc985" d="M-3 -22H18V-20H-3ZM-3 -12H18V-10H-3ZM-1 -18H0V0H-1ZM13 -18H14V0H13Z"/>
</g>`;

const question = `<path transform="translate(-1 25)" fill="#eff7ff" stroke="#334764" stroke-width="3" paint-order="stroke"
  d="M-8 -36h4v-4h10v4h4v9h-4v4h-4v4h-5v-7h4v-4h4v-5h-8v4h-5zM-3 -16h5v5h-5z"/>`;
const paused = `<g transform="scale(1.5) translate(-7 -7)">
  <path fill="#40281f" d="M0 0H14V14H0Z"/><path fill="#ed733f" d="M1 1H13V13H1Z"/>
  <path fill="white" d="M4 3H6V11H4ZM8 3H10V11H8Z"/>
</g>`;

// Select one fixed sprite per status, shared by the goal and its threads.
const frame = '<use href="#hill-frame"/>';
const hill = '<use href="#hill-art" y="25"/>';
const base = `<g clip-path="url(#hill-base)">
  ${hill}
  <path d="M-5 9H24V25H-5Z"/>
  <path fill="#05272b" opacity=".43" d="M-5 19H4V16H11V12H24V25H-5Z"/>
  <path fill="#06242a" opacity=".46" d="M5 25V22H12V19H17V16H24V25Z"/>
</g>`;
const partial = `<g clip-path="url(#hill-partial)">${hill}</g>`;
const sprites = {
  'Not Started': question,
  Waiting: frame + base,
  'In Progress': crane + frame + partial + scaffold,
  Done: hill,
  Blocked: frame + partial + scaffold + paused,
};

function anthill(status) {
  return `<g class="anthill" color="${colors[status]}" fill="currentColor">${sprites[status]}</g>`;
}

export function radio(post, positions, active) {
  if (!post || !active[post.sender] || !positions.has(post.sender)) return '';
  const [x,y] = positions.get(post.sender);
  const targets = new Set(post.mentions || []);
  if (targets.has('all')) for (const name of positions.keys()) targets.add(name);
  targets.delete(post.sender);
  return [...targets].filter(n=>positions.has(n)).map(name=>{
    const [tx,ty] = positions.get(name);
    const length = Math.hypot(tx-x,ty-y);
    const angle = Math.atan2(ty-y,tx-x)*180/Math.PI;
    const waves = [0,1,2,3,4].map(i=>`<g class="radio-wave" style="--delay:${i*85}ms">
      <path d="M-7 -16Q7 0 -7 16" stroke="#6deaff" stroke-width="5" opacity=".28"/>
      <path d="M-7 -16Q7 0 -7 16" stroke="#ddfbff" stroke-width="2"/>
    </g>`).join('');
    return `<g class="radio-link" pointer-events="none" fill="none" shape-rendering="geometricPrecision">
      <g transform="translate(${x} ${y}) rotate(${angle})" style="--reach:${length}px">${waves}</g>
      <g transform="translate(${tx} ${ty})" stroke="#9effee" stroke-width="2">
        <circle class="radio-receive" r="20"/><circle class="radio-receive" r="20" style="animation-delay:1.28s"/>
      </g>
    </g>`;
  }).join('');
}

function caption(title, status, color, escape) {
  const name = title.length > 26 ? title.slice(0,25)+'…' : title;
  return `<g class="map-caption" text-anchor="middle">
    <text y="51" fill="${color===colors['Not Started']?'#dfedfc':'#f3f8f6'}" font-size="18" font-weight="700">${escape(name)}</text>
    <text y="71" fill="${color}" font-size="14" font-weight="700" letter-spacing="1.2">${status}</text>
  </g>`;
}

export function buildMap(sectors, members, posts, escape, activeSignals = {}, selected) {
  const grid = sectors.map((s,i)=>{
    const [col,row] = cell(i);
    return {s,row,x:420+col*360,y:103+rowHeight*row};
  });
  const w = Math.max(1040,...grid.map(site=>site.x+260));
  const h = Math.max(2,...grid.map(site=>site.row+1))*rowHeight;
  const mid = h/2;
  const workers = new Map(members.filter(m=>m.role!=='coordinator' && m.state!=='removed').map(m=>[m.name,m]));
  // Center the visible coordinator and hammer, excluding the empty swing space.
  const positions = new Map([['coordinator',[113,mid+6]]]);
  let sites='', markers='', clearings='';
  grid.forEach((site,i)=>{
    const {x,y,s} = site;
    const color = colors[s.status];
    const hidden = s.status === 'Not Started';
    const crew = [...new Set(s.taskNames)].map(name=>workers.get(name)).filter(Boolean);
    clearings += sight(site);
    let ants='';
    if (!hidden) crew.forEach((m,j)=>{
      // Alternate sides in assignment order. Align both columns above the caption.
      const left = j%2===0;
      const count = left ? Math.ceil(crew.length/2) : Math.floor(crew.length/2);
      const height = Math.min(54, 118/Math.ceil(crew.length/2));
      const width = height*116/54;
      const cx = (left ? -1 : 1)*(59+width/2);
      const cy = 30 - (count-Math.floor(j/2)-.5)*height;
      positions.set(m.name,[x+cx,y+cy]);
      ants += `<g transform="translate(${cx-width/2} ${cy-height/2})">
        ${renderSideAntSVG(m.name,{width,height,state:m.state,antennaSignal:activeSignals[m.name],facing:left?'right':'left',role:m.role,tier:m.tier})}
        <rect data-filter-team="${escape(m.name)}" width="${width}" height="${height}" fill="transparent">
          <title>@${escape(m.name)} · ${m.tier}</title>
        </rect>
      </g>`;
    });
    const status = s.status.toUpperCase();
    const marker = anthill(s.status);
    if (!hidden) sites += `<g transform="translate(${x} ${y})">
      <ellipse cy="10" rx="157" ry="87" fill="url(#clearing)"/>
      <path d="M-101 28h13v3h-13zM87 35h9v3h-9zM-79-14h7v3h-7zM75-26h13v3H75z" fill="#427465" opacity=".64"/>
      ${marker}
    </g>`;
    markers += `<g transform="translate(${x} ${y})">
      ${hidden ? marker : ''}
      <g data-zone="${i}" class="${selected===s.id?'is-selected':''}" color="${color}">
        <title>${escape(s.title)} · ${status} · ${s.builtCount}/${s.totalCount}</title>
        <rect x="-136" y="-76" width="272" height="151" fill="transparent"/>
        ${caption(s.title,status+' · '+s.builtCount+'/'+s.totalCount,color,escape)}
      </g>
      ${ants}
    </g>`;
  });
  const completed = sectors.reduce((sum,s)=>sum+s.builtCount,0);
  const total = sectors.reduce((sum,s)=>sum+s.totalCount,0);
  const goalStatus = groupStatus(sectors.map(s=>s.status));
  return `<div class="build-map">
    <div class="map-viewport"><svg style="--map-width:${Math.round(w*.74)}px" viewBox="0 0 ${w} ${h}" shape-rendering="crispEdges" aria-label="Project map">
    ${hillArt}${terrain(w,h)}
    <g transform="translate(113 ${mid})" color="${colors[goalStatus]}" data-filter-team="all">
      <ellipse rx="142" ry="132" fill="url(#clearing)"/>
      <g transform="translate(0 -73) scale(1.5)">${anthill(goalStatus)}</g>
      <g transform="translate(-75.5 -23)">${renderSideAntSVG('coordinator',{width:128,height:61,facing:'left',antennaSignal:activeSignals.coordinator,role:'coordinator'})}</g>
      ${caption('Goal',goalStatus.toUpperCase()+' · '+completed+'/'+total,colors[goalStatus],escape)}
    </g>
    ${sites}${fog(w,h,mid,clearings)}${markers}${radio(posts.at(-1),positions,activeSignals)}</svg></div>
  </div>`;
}
