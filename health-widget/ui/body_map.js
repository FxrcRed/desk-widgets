// Pure-local interactive 3-view human body map (Front / Side / Back) for Daily Health.
// Maps general anatomical regions from non-sensitive (or unlocked) body notes and circles problem areas.
(() => {
  const SEVERITY_RANK = { info: 1, warn: 2, danger: 3 };

  const DANGER_RE = /发作|疼|痛|炎|伤|肿|拉伤|扭伤|撕裂|麻|pain|acute|inflamm|injur|tendon/i;
  const WARN_RE = /酸|胀|紧|僵|前倾|驼背|圆肩|不适|疲劳|乏力|偏紧|sore|tight|stiff|posture|strain|ache/i;

  function classifySeverity(cond) {
    const text = `${cond?.name || ""} ${cond?.status || ""}`;
    if (DANGER_RE.test(text)) return "danger";
    if (WARN_RE.test(text)) return "warn";
    return "info";
  }

  // Anatomical regions & their exact circle anchors across Front / Side / Back views (viewBox 0 0 330 220).
  // Front cx=55 (viewer-left = anatomical right), Side cx=165 (facing right), Back cx=275 (viewer-right = anatomical right).
  const REGIONS = {
    head: {
      zh: "头部", en: "Head",
      spots: [
        { view: "front", cx: 55, cy: 29, rx: 12, ry: 13 },
        { view: "side", cx: 166, cy: 29, rx: 13, ry: 13 },
      ],
    },
    neck: {
      zh: "颈部", en: "Neck",
      spots: [
        { view: "front", cx: 55, cy: 44, rx: 10, ry: 7.5 },
        { view: "side", cx: 165, cy: 43, rx: 11, ry: 8.5 },
        { view: "back", cx: 275, cy: 44, rx: 10, ry: 7.5 },
      ],
    },
    shoulder_l: {
      zh: "左肩", en: "L Shoulder",
      spots: [
        { view: "front", cx: 74, cy: 55, rx: 9.5, ry: 9.5 },
        { view: "back", cx: 256, cy: 55, rx: 9.5, ry: 9.5 },
      ],
    },
    shoulder_r: {
      zh: "右肩", en: "R Shoulder",
      spots: [
        { view: "front", cx: 36, cy: 55, rx: 9.5, ry: 9.5 },
        { view: "back", cx: 294, cy: 55, rx: 9.5, ry: 9.5 },
      ],
    },
    upper_back: {
      zh: "上背/肩", en: "Upper Back",
      spots: [
        { view: "side", cx: 158, cy: 62, rx: 11, ry: 14 },
        { view: "back", cx: 275, cy: 63, rx: 18, ry: 13 },
      ],
    },
    chest: {
      zh: "胸部", en: "Chest",
      spots: [
        { view: "front", cx: 55, cy: 65, rx: 16, ry: 11 },
        { view: "side", cx: 171, cy: 64, rx: 10, ry: 11 },
      ],
    },
    abdomen: {
      zh: "腹部", en: "Abdomen",
      spots: [
        { view: "front", cx: 55, cy: 86, rx: 14, ry: 11 },
        { view: "side", cx: 170, cy: 86, rx: 10, ry: 11 },
      ],
    },
    lower_back: {
      zh: "腰部", en: "Lower Back",
      spots: [
        { view: "side", cx: 158, cy: 89, rx: 10, ry: 11 },
        { view: "back", cx: 275, cy: 89, rx: 15, ry: 11 },
      ],
    },
    pelvis: {
      zh: "骨盆/髋", en: "Pelvis / Hip",
      spots: [
        { view: "front", cx: 55, cy: 102, rx: 17, ry: 8.5 },
        { view: "side", cx: 164, cy: 102, rx: 12.5, ry: 9.5 },
        { view: "back", cx: 275, cy: 103, rx: 17, ry: 9 },
      ],
    },
    glute: {
      zh: "臀部", en: "Glutes",
      spots: [
        { view: "side", cx: 157, cy: 109, rx: 11, ry: 11 },
        { view: "back", cx: 275, cy: 110, rx: 18, ry: 11 },
      ],
    },
    arm_l: {
      zh: "左手臂", en: "L Arm",
      spots: [
        { view: "front", cx: 80, cy: 82, rx: 8.5, ry: 16 },
        { view: "back", cx: 250, cy: 82, rx: 8.5, ry: 16 },
      ],
    },
    arm_r: {
      zh: "右手臂", en: "R Arm",
      spots: [
        { view: "front", cx: 30, cy: 82, rx: 8.5, ry: 16 },
        { view: "back", cx: 300, cy: 82, rx: 8.5, ry: 16 },
      ],
    },
    wrist_l: {
      zh: "左手腕", en: "L Wrist",
      spots: [
        { view: "front", cx: 85, cy: 112, rx: 10, ry: 10 },
        { view: "back", cx: 245, cy: 112, rx: 10, ry: 10 },
      ],
    },
    wrist_r: {
      zh: "右手腕", en: "R Wrist",
      spots: [
        { view: "front", cx: 25, cy: 112, rx: 10, ry: 10 },
        { view: "back", cx: 305, cy: 112, rx: 10, ry: 10 },
      ],
    },
    thigh_l: {
      zh: "左大腿", en: "L Thigh",
      spots: [
        { view: "front", cx: 64, cy: 134, rx: 8.5, ry: 14.5 },
        { view: "back", cx: 266, cy: 134, rx: 8.5, ry: 14.5 },
      ],
    },
    thigh_r: {
      zh: "右大腿", en: "R Thigh",
      spots: [
        { view: "front", cx: 46, cy: 134, rx: 8.5, ry: 14.5 },
        { view: "side", cx: 165, cy: 134, rx: 9.5, ry: 14.5 },
        { view: "back", cx: 284, cy: 134, rx: 8.5, ry: 14.5 },
      ],
    },
    knee_l: {
      zh: "左膝", en: "L Knee",
      spots: [
        { view: "front", cx: 64, cy: 152, rx: 8.5, ry: 8.5 },
        { view: "back", cx: 266, cy: 152, rx: 8.5, ry: 8.5 },
      ],
    },
    knee_r: {
      zh: "右膝", en: "R Knee",
      spots: [
        { view: "front", cx: 46, cy: 152, rx: 8.5, ry: 8.5 },
        { view: "side", cx: 166, cy: 152, rx: 9.5, ry: 9 },
        { view: "back", cx: 284, cy: 152, rx: 8.5, ry: 8.5 },
      ],
    },
    calf_l: {
      zh: "左小腿", en: "L Calf",
      spots: [
        { view: "front", cx: 64, cy: 171, rx: 8, ry: 14 },
        { view: "back", cx: 266, cy: 171, rx: 8, ry: 14 },
      ],
    },
    calf_r: {
      zh: "右小腿", en: "R Calf",
      spots: [
        { view: "front", cx: 46, cy: 171, rx: 8, ry: 14 },
        { view: "side", cx: 164, cy: 171, rx: 9, ry: 14 },
        { view: "back", cx: 284, cy: 171, rx: 8, ry: 14 },
      ],
    },
    ankle_l: {
      zh: "左脚踝", en: "L Ankle",
      spots: [
        { view: "front", cx: 64, cy: 189, rx: 8.5, ry: 7.5 },
        { view: "back", cx: 266, cy: 189, rx: 8.5, ry: 7.5 },
      ],
    },
    ankle_r: {
      zh: "右脚踝", en: "R Ankle",
      spots: [
        { view: "front", cx: 46, cy: 189, rx: 8.5, ry: 7.5 },
        { view: "side", cx: 167, cy: 189, rx: 10, ry: 7.5 },
        { view: "back", cx: 284, cy: 189, rx: 8.5, ry: 7.5 },
      ],
    },
  };

  function _sides(text) {
    const hasR = /右|right/i.test(text);
    const hasL = /左|left/i.test(text);
    const both = /双侧|两侧|两边|both/i.test(text) || (!hasR && !hasL);
    return { left: both || hasL, right: both || hasR };
  }

  function _matchTextRegions(text, sideHintText) {
    const t = String(text || "");
    if (!t.trim()) return [];
    const s = _sides(sideHintText || t);
    const out = [];
    const add = (key) => {
      if (REGIONS[key] && !out.includes(key)) out.push(key);
    };
    const addPair = (base) => {
      if (s.right) add(`${base}_r`);
      if (s.left) add(`${base}_l`);
    };

    if (/头前倾|脖子|颈椎|颈|neck|cervical/i.test(t)) add("neck");
    else if (/偏头痛|头痛|头晕|头部|headache/i.test(t)) add("head");

    if (/圆肩|驼背|上背|肩胛|斜方|thoracic|kyphosis|upper back/i.test(t)) add("upper_back");
    if (/肩颈|肩膀|肩周|左肩|右肩|shoulder/i.test(t)) {
      if (/左肩|右肩|left shoulder|right shoulder/i.test(t)) addPair("shoulder");
      else add("upper_back");
    }

    if (/胸|chest|pec/i.test(t)) add("chest");
    if (/腰|下背|腰椎|lumbar|lower back/i.test(t)) add("lower_back");
    if (/骨盆|髋|胯|pelvis|hip/i.test(t)) add("pelvis");
    if (/胃|腹|肠|消化|stomach|abdomen|gut/i.test(t)) add("abdomen");
    if (/臀|坐骨|尾骨|glute|pelvic/i.test(t)) add("glute");

    if (/手腕|腕|腱鞘|手掌|手指|右手|左手|wrist|hand|tendon/i.test(t)) addPair("wrist");
    else if (/手臂|前臂|上臂|肘|arm|elbow|forearm/i.test(t)) addPair("arm");

    if (/大腿|股四头|腘绳|thigh|quad|hamstring/i.test(t)) addPair("thigh");
    if (/膝|髌|knee/i.test(t)) addPair("knee");
    if (/小腿|胫|跟腱|calf|shin/i.test(t)) addPair("calf");
    if (/脚踝|踝|脚底|足底|足弓|脚背|ankle|foot/i.test(t)) addPair("ankle");

    return out;
  }

  // Match strictly from name first (with status used for laterality), falling back to status only if name has no body part.
  // Never scans action column so unrelated rehab references (e.g. "after right hand heals") never false-circle.
  function resolveConditionRegions(cond) {
    if (!cond) return [];
    const name = String(cond.name || "");
    const status = String(cond.status || "");
    const sideHint = `${name} ${status}`;
    let keys = _matchTextRegions(name, sideHint);
    if (!keys.length) keys = _matchTextRegions(status, sideHint);
    return keys;
  }

  function summarizeRegions(keys, isEn) {
    if (!keys || !keys.length) return "";
    const labels = [];
    const push = (zh, en) => {
      const lbl = isEn ? en : zh;
      if (!labels.includes(lbl)) labels.push(lbl);
    };
    const has = (k) => keys.includes(k);
    const pair = (base, bothZh, bothEn) => {
      if (has(`${base}_l`) && has(`${base}_r`)) {
        push(bothZh, bothEn);
        return true;
      }
      return false;
    };
    const pairedBases = [
      ["thigh", "双侧大腿", "Both Thighs"],
      ["knee", "双膝", "Both Knees"],
      ["calf", "双小腿", "Both Calves"],
      ["ankle", "双脚踝", "Both Ankles"],
      ["wrist", "双手腕", "Both Wrists"],
      ["arm", "双臂", "Both Arms"],
      ["shoulder", "双肩", "Both Shoulders"],
    ];
    const consumed = new Set();
    for (const [base, bZh, bEn] of pairedBases) {
      if (pair(base, bZh, bEn)) {
        consumed.add(`${base}_l`);
        consumed.add(`${base}_r`);
      }
    }
    for (const k of keys) {
      if (consumed.has(k) || !REGIONS[k]) continue;
      push(REGIONS[k].zh, REGIONS[k].en);
    }
    return labels.join(" · ");
  }

  function buildBodyMapModel(conditions, masked) {
    const visible = (conditions || []).filter((c) => !masked || !c.sensitive);
    const regionMap = new Map();
    const rowMeta = new Map();

    for (const c of visible) {
      const keys = resolveConditionRegions(c);
      const severity = classifySeverity(c);
      rowMeta.set(c.row, { keys, severity });
      for (const k of keys) {
        if (!regionMap.has(k)) {
          regionMap.set(k, { key: k, severity, rows: [], names: [] });
        }
        const entry = regionMap.get(k);
        if (SEVERITY_RANK[severity] > SEVERITY_RANK[entry.severity]) {
          entry.severity = severity;
        }
        if (!entry.rows.includes(c.row)) entry.rows.push(c.row);
        if (c.name && !entry.names.includes(c.name)) entry.names.push(c.name);
      }
    }

    return { regionMap, rowMeta };
  }

  function escapeAttr(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // Minimalist medical-infographic 3-view human silhouettes (Front cx=55, Side cx=165, Back cx=275; y=18..196).
  const SILHOUETTES = `
    <!-- Front View (cx=55) -->
    <g class="bm-figure bm-front">
      <ellipse class="bm-body" cx="55" cy="29" rx="8.5" ry="10.2"/>
      <path class="bm-body" d="
        M 50.8 39.2 L 50.8 44.5 Q 43 45.8 36.5 49.5
        Q 31.5 52.5 29.8 60 L 25.2 92 L 22.8 109.5
        Q 21.8 115 24.5 117.5 Q 27.2 117.5 27.8 111
        L 31.5 91.5 L 35.8 67.5 L 37.2 76.5
        Q 38.6 85.5 39.2 91 Q 37.2 99.5 37.2 108
        L 40.2 146 L 41.8 186.5 L 39.5 192.8
        Q 39.5 195 45.2 195 L 49.2 194.5 L 49.6 186.5
        L 52.2 148 L 54.4 114.5 L 55.6 114.5
        L 57.8 148 L 60.4 186.5 L 60.8 194.5
        L 64.8 195 Q 70.5 195 70.5 192.8 L 68.2 186.5
        L 69.8 146 L 72.8 108 Q 72.8 99.5 70.8 91
        Q 71.4 85.5 72.8 76.5 L 74.2 67.5 L 78.5 91.5
        L 82.2 111 Q 82.8 117.5 85.5 117.5 Q 88.2 115 87.2 109.5
        L 84.8 92 L 80.2 60 Q 78.5 52.5 73.5 49.5
        Q 67 45.8 59.2 44.5 L 59.2 39.2 Z"/>
      <path class="bm-detail" d="M 42 52.5 Q 55 55.5 68 52.5 M 44 68 Q 55 71 66 68 M 55 47 V 99 M 42 101 Q 55 106 68 101"/>
    </g>

    <!-- Side View (cx=165, facing right) -->
    <g class="bm-figure bm-side">
      <path class="bm-body" d="
        M 164.0 18.6
        C 169.8 18.6 172.8 22.8 172.5 29.0
        L 174.4 31.8 L 172.0 33.4 L 172.1 36.8
        Q 169.6 39.2 167.2 38.8 L 167.8 45.2
        Q 174.5 48.8 175.8 58 Q 176.8 68 174.5 77
        Q 173.2 84.5 174.0 93 Q 174.8 101.5 172.8 110.5
        L 171.2 147.5 L 169.8 186.5 L 177.2 192.2
        Q 178.5 194.8 174.2 195 L 159.2 195
        Q 157.5 194.5 158.2 191.5 L 160.2 186
        L 158.2 148 Q 154.5 127 154.2 110
        Q 153.5 101 156.5 92.5 Q 158.5 85 156.5 75
        Q 154.2 63 156.2 52.5 Q 158 46.5 160.8 44.5
        L 160.6 38.6
        C 156.8 36.2 155.8 31.5 156.2 26.5
        C 156.7 21.2 159.5 18.6 164.0 18.6 Z"/>
      <path class="bm-detail" d="
        M 162.5 44.5 Q 158.5 60 160.2 76 Q 162.2 89 159.8 103
        M 165.5 53 L 163.8 83 L 166.2 110"/>
    </g>

    <!-- Back View (cx=275) -->
    <g class="bm-figure bm-back">
      <ellipse class="bm-body" cx="275" cy="29" rx="8.5" ry="10.2"/>
      <path class="bm-body" d="
        M 270.8 39.2 L 270.8 44.5 Q 263 45.8 256.5 49.5
        Q 251.5 52.5 249.8 60 L 245.2 92 L 242.8 109.5
        Q 241.8 115 244.5 117.5 Q 247.2 117.5 247.8 111
        L 251.5 91.5 L 255.8 67.5 L 257.2 76.5
        Q 258.6 85.5 259.2 91 Q 257.2 99.5 257.2 108
        L 260.2 146 L 261.8 186.5 L 259.5 192.8
        Q 259.5 195 265.2 195 L 269.2 194.5 L 269.6 186.5
        L 272.2 148 L 274.4 114.5 L 275.6 114.5
        L 277.8 148 L 280.4 186.5 L 280.8 194.5
        L 284.8 195 Q 290.5 195 290.5 192.8 L 288.2 186.5
        L 289.8 146 L 292.8 108 Q 292.8 99.5 290.8 91
        Q 291.4 85.5 292.8 76.5 L 294.2 67.5 L 298.5 91.5
        L 302.2 111 Q 302.8 117.5 305.5 117.5 Q 308.2 115 307.2 109.5
        L 304.8 92 L 300.2 60 Q 298.5 52.5 293.5 49.5
        Q 287 45.8 279.2 44.5 L 279.2 39.2 Z"/>
      <path class="bm-detail" d="M 275 45 V 108 M 263 55 Q 268 64 265 73 M 287 55 Q 282 64 285 73 M 261 112 Q 275 117 289 112"/>
    </g>
  `;

  function renderBodyMapSvg(model, { isEn = false, selectedRegion = null, highlightRegions = null } = {}) {
    const hiSet = new Set(highlightRegions || []);
    if (selectedRegion) hiSet.add(selectedRegion);

    const spotsHtml = [];
    for (const [key, info] of model.regionMap.entries()) {
      const reg = REGIONS[key];
      if (!reg) continue;
      const isActive = hiSet.has(key);
      const isDimmed = hiSet.size > 0 && !isActive;
      const title = `${isEn ? reg.en : reg.zh}: ${info.names.join(" / ")}`;
      for (const sp of reg.spots) {
        spotsHtml.push(`
          <g class="bm-hotspot tone-${info.severity}${isActive ? " is-active" : ""}${isDimmed ? " is-dim" : ""}" data-region-key="${key}" role="button" tabindex="0">
            <title>${escapeAttr(title)}</title>
            <ellipse class="bm-halo" cx="${sp.cx}" cy="${sp.cy}" rx="${sp.rx + 2.2}" ry="${sp.ry + 2.2}"/>
            <ellipse class="bm-ring" cx="${sp.cx}" cy="${sp.cy}" rx="${sp.rx}" ry="${sp.ry}"/>
            <circle class="bm-dot" cx="${sp.cx}" cy="${sp.cy}" r="2.2"/>
          </g>
        `);
      }
    }

    const lblFront = isEn ? "Front" : "正面";
    const lblSide = isEn ? "Side" : "侧面";
    const lblBack = isEn ? "Back" : "背面";
    const lblR = isEn ? "R" : "右";
    const lblL = isEn ? "L" : "左";

    return `
      <svg class="bm-svg" viewBox="0 0 330 220" width="330" height="220" fill="none" aria-label="${escapeAttr(isEn ? "Three-view body map" : "人体三视图")}">
        <line class="bm-ground" x1="14" y1="196.5" x2="316" y2="196.5"/>
        <line class="bm-sep" x1="110" y1="18" x2="110" y2="196"/>
        <line class="bm-sep" x1="220" y1="18" x2="220" y2="196"/>
        ${SILHOUETTES}
        ${spotsHtml.join("")}
        <text class="bm-side-tag" x="15" y="102">${lblR}</text>
        <text class="bm-side-tag" x="95" y="102">${lblL}</text>
        <text class="bm-side-tag" x="235" y="102">${lblL}</text>
        <text class="bm-side-tag" x="315" y="102">${lblR}</text>
        <text class="bm-view-lbl" x="55" y="212">${lblFront}</text>
        <text class="bm-view-lbl" x="165" y="212">${lblSide}</text>
        <text class="bm-view-lbl" x="275" y="212">${lblBack}</text>
      </svg>
    `;
  }

  const apiObj = {
    REGIONS,
    classifySeverity,
    resolveConditionRegions,
    summarizeRegions,
    buildBodyMapModel,
    renderBodyMapSvg,
  };

  if (typeof window !== "undefined") window.BodyMap = apiObj;
  if (typeof module !== "undefined" && module.exports) module.exports = apiObj;
})();
