// Pure-local 2D joint-skeleton SVG exercise diagrams with analytical 2-link IK.
// Zero network/external assets; animates ONLY when expanded AND visible in viewport.
(() => {
  const MATCHERS = [
    { key: "single_leg_bridge", patterns: ["单腿臀桥", "single-leg", "single leg"] },
    { key: "bulgarian_split", patterns: ["保加利亚", "分腿蹲", "bulgarian", "split squat"] },
    { key: "wall_sit", patterns: ["靠墙静蹲", "静蹲", "wall sit"] },
    { key: "wall_angels", patterns: ["靠墙天使", "俯卧 y-w", "y-w", "wall angel"] },
    { key: "chin_tuck", patterns: ["收下巴", "chin tuck"] },
    { key: "chest_stretch", patterns: ["开胸", "墙角", "门框", "chest stretch", "doorway"] },
    { key: "hip_flexor_stretch", patterns: ["髋屈肌", "跪姿", "hip flexor"] },
    { key: "treadmill_incline", patterns: ["跑步机", "坡度快走", "坡度", "平坡轻走", "treadmill", "incline"] },
    { key: "elliptical", patterns: ["椭圆机", "elliptical"] },
    { key: "outdoor_walk", patterns: ["户外快走", "快走", "轻有氧", "brisk walk", "walk"] },
    { key: "cycling", patterns: ["单车", "骑行", "cycling", "bike"] },
    { key: "squat", patterns: ["深蹲", "squat"] },
    { key: "lunge", patterns: ["箭步蹲", "lunge"] },
    { key: "glute_bridge", patterns: ["臀桥", "hip thrust", "glute bridge"] },
    { key: "calf_raise", patterns: ["提踵", "calf"] },
    { key: "plank", patterns: ["前臂平板", "平板支撑", "平板", "plank"] },
    { key: "back_extension", patterns: ["山羊挺身", "挺身", "back extension", "hyperextension"] },
    { key: "dead_bug", patterns: ["死虫", "dead bug"] },
    { key: "push_up", patterns: ["俯卧撑", "push-up", "pushup"] },
    { key: "band_row", patterns: ["弹力带", "划船", "band row", "row"] },
  ];

  const DETAIL_TOKENS = {
    squat: ["深蹲", "squat"],
    lunge: ["箭步蹲", "lunge"],
    glute_bridge: ["臀桥", "glute bridge"],
    calf_raise: ["提踵", "calf"],
    plank: ["前臂平板", "平板支撑", "平板", "plank"],
    single_leg_bridge: ["单腿臀桥", "single-leg"],
    bulgarian_split: ["保加利亚", "分腿蹲", "bulgarian"],
    wall_sit: ["靠墙静蹲", "wall sit"],
    back_extension: ["山羊挺身", "back extension"],
    dead_bug: ["死虫", "dead bug"],
    treadmill_incline: ["跑步机", "坡度快走", "平坡轻走", "treadmill"],
    elliptical: ["椭圆机", "e3", "elliptical"],
    outdoor_walk: ["户外快走", "outdoor"],
    cycling: ["单车", "cycling"],
    hip_flexor_stretch: ["髋屈肌", "hip flexor"],
    chest_stretch: ["开胸", "墙角开胸", "门框", "chest stretch"],
    chin_tuck: ["收下巴", "chin tuck"],
    wall_angels: ["靠墙天使", "俯卧 y-w", "y-w", "wall angel"],
    push_up: ["俯卧撑", "push-up"],
    band_row: ["弹力带", "划船", "band row"],
  };

  function matchKey(text) {
    const low = String(text || "").toLowerCase();
    if (!low) return "default";
    for (const entry of MATCHERS) {
      if (entry.patterns.some((p) => low.includes(p))) return entry.key;
    }
    return "default";
  }

  // ---- Geometry & Analytical 2-Link Inverse Kinematics ----
  const f = (n) => Math.round(n * 10) / 10;
  const lerp = (a, b, u) => a + (b - a) * u;
  const lp = (p0, p1, u) => [lerp(p0[0], p1[0], u), lerp(p0[1], p1[1], u)];
  const ease = (u) => {
    const c = Math.max(0, Math.min(1, u));
    return c * c * (3 - 2 * c);
  };

  // Smooth go-hold-return wave in [0, 1] with configurable phases.
  function wave(t, goEnd = 0.45, holdEnd = 0.62, backEnd = 0.94) {
    const p = ((t % 1) + 1) % 1;
    if (p < goEnd) return ease(p / goEnd);
    if (p < holdEnd) return 1;
    if (p < backEnd) return 1 - ease((p - holdEnd) / (backEnd - holdEnd));
    return 0;
  }

  // Analytical 2-bone IK in SVG y-down coords. bend=+1 bends along (dy, -dx).
  function ik(root, target, l1, l2, bend = 1) {
    const dx = target[0] - root[0];
    const dy = target[1] - root[1];
    const raw = Math.hypot(dx, dy) || 0.001;
    const d = Math.max(Math.abs(l1 - l2) + 0.05, Math.min(l1 + l2 - 0.05, raw));
    const a = (l1 * l1 - l2 * l2 + d * d) / (2 * d);
    const h = Math.sqrt(Math.max(0, l1 * l1 - a * a));
    const ux = dx / raw;
    const uy = dy / raw;
    return [root[0] + a * ux + bend * h * uy, root[1] + a * uy - bend * h * ux];
  }

  // Extend a point along unit direction from root by length len.
  function ray(root, toward, len) {
    const dx = toward[0] - root[0];
    const dy = toward[1] - root[1];
    const d = Math.hypot(dx, dy) || 1;
    return [root[0] + (dx / d) * len, root[1] + (dy / d) * len];
  }

  // SVG primitive builders
  const ln = (cls, a, b, extra = "") =>
    `<line class="${cls}" x1="${f(a[0])}" y1="${f(a[1])}" x2="${f(b[0])}" y2="${f(b[1])}"${extra}/>`;
  const poly = (cls, pts, extra = "") =>
    `<path class="${cls}" d="M${pts.map((p) => `${f(p[0])} ${f(p[1])}`).join("L")}"${extra}/>`;
  const head = (c, r = 4.0) => `<circle class="ex-head" cx="${f(c[0])}" cy="${f(c[1])}" r="${r}"/>`;
  const dot = (c, r = 2.2) => `<circle class="ex-dot" cx="${f(c[0])}" cy="${f(c[1])}" r="${r}"/>`;

  // ---- 20 Joint-Articulated Exercise Definitions (88 x 64) ----
  const EXERCISES = {
    // 1. 徒手深蹲: feet glued at (45, 55), upright start -> parallel squat, crisp rise
    squat: {
      dur: 3400,
      previewT: 0.48,
      render(t) {
        const u = wave(t, 0.52, 0.68, 0.92);
        const ankle = [45, 55];
        const toe = [51, 55];
        const hip = lp([44.5, 28.5], [34, 42], u);
        const knee = ik(hip, ankle, 13.5, 13.5, 1);
        const sh = lp([44.5, 15.5], [45, 29], u);
        const hd = ray(hip, sh, Math.hypot(sh[0] - hip[0], sh[1] - hip[1]) + 4.7);
        const hand = lp([46, 28], [60, 29], u);
        const elbow = ik(sh, hand, 7.5, 7.5, -1);
        return (
          `<line class="ex-prop" x1="14" y1="56" x2="74" y2="56"/>` +
          `<path class="ex-guide" d="M24 22V39M21.5 36.5L24 39l2.5-2.5"/>` +
          poly("ex-far", [hip, [knee[0] - 2.5, knee[1]], [ankle[0] - 2, ankle[1]]]) +
          poly("ex-accent-limb", [hip, knee, ankle, toe]) +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, elbow, hand]) +
          head(hd, 4.0) +
          dot(hip, 2.0)
        );
      },
    },

    // 2. 箭步蹲: front foot glued (58, 55), rear toe glued (26, 55), upright torso drops vertically
    lunge: {
      dur: 2800,
      previewT: 0.50,
      render(t) {
        const u = wave(t, 0.46, 0.60, 0.94);
        const fAnkle = [58, 55];
        const fToe = [64, 55];
        const rToe = [26, 55];
        const hip = lp([43, 31], [43, 41], u);
        const fKnee = ik(hip, fAnkle, 15.5, 14.5, 1);
        const rKnee = ik(hip, rToe, 14.5, 14.5, 1);
        const sh = [hip[0], hip[1] - 13.5];
        const hd = [sh[0], sh[1] - 4.8];
        return (
          `<line class="ex-prop" x1="12" y1="56" x2="76" y2="56"/>` +
          `<path class="ex-guide" d="M43 8V15M40.8 12.8L43 15l2.2-2.2"/>` +
          poly("ex-far", [hip, rKnee, rToe]) +
          poly("ex-accent-limb", [hip, fKnee, fAnkle, fToe]) +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, [sh[0] - 4, sh[1] + 6], [sh[0] + 1, sh[1] + 11]]) +
          head(hd, 3.9) +
          dot(fKnee, 2.0)
        );
      },
    },

    // 3. 臀桥: upper back glued on flat bench (26, 41), foot glued (65, 54), hips drive to neutral lockout
    glute_bridge: {
      dur: 2900,
      previewT: 0.52,
      render(t) {
        const u = wave(t, 0.40, 0.64, 0.92);
        const sh = [26, 41];
        const hd = [20, 36.5];
        const ankle = [65, 54];
        const toe = [70, 54];
        const hip = lp([46, 49.5], [46, 36.5], u);
        const knee = ik(hip, ankle, 16.5, 16.5, 1);
        return (
          `<line class="ex-prop" x1="10" y1="55" x2="78" y2="55"/>` +
          `<rect class="ex-prop-fill" x="12" y="42" width="17" height="13" rx="2.5"/>` +
          `<path class="ex-guide" d="M46 47V29M43.5 31.5L46 29l2.5 2.5"/>` +
          poly("ex-far", [hip, [knee[0] - 2, knee[1] + 1], [ankle[0] - 2, ankle[1]]]) +
          ln("ex-torso", sh, hip) +
          poly("ex-accent-limb", [hip, knee, ankle, toe]) +
          ln("ex-limb", [sh[0] + 2, sh[1] + 1], [sh[0] + 10, sh[1] + 5]) +
          head(hd, 3.8) +
          dot(hip, 2.5)
        );
      },
    },

    // 4. 提踵: fingertips glued on wall (64, 24), toes glued (47, 55), heel pivots up 6px
    calf_raise: {
      dur: 2400,
      previewT: 0.50,
      render(t) {
        const u = wave(t, 0.42, 0.60, 0.92);
        const lift = u * 5.8;
        const toe = [47, 55];
        const heel = [41, 55 - lift];
        const ankle = [42.5, 52.5 - lift];
        const knee = [43, 41 - lift];
        const hip = [43, 29 - lift];
        const sh = [43, 16.5 - lift];
        const hd = [43, 11.8 - lift];
        const hand = [63, 23];
        const elbow = ik(sh, hand, 10.5, 11.5, -1);
        return (
          `<line class="ex-prop" x1="18" y1="56" x2="72" y2="56"/>` +
          `<line class="ex-prop" x1="64" y1="9" x2="64" y2="56"/>` +
          `<path class="ex-guide" d="M29 51V39M26.5 41.5L29 39l2.5 2.5"/>` +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, elbow, hand]) +
          poly("ex-limb", [hip, knee, ankle]) +
          poly("ex-accent-limb", [ankle, heel, toe]) +
          head(hd, 3.8) +
          dot(heel, 2.1)
        );
      },
    },

    // 5. 前臂平板支撑: low horizontal plank, forearms & toes glued, subtle rib/core brace breathing
    plank: {
      dur: 3200,
      previewT: 0.50,
      render(t) {
        const u = wave(t, 0.45, 0.55, 0.95);
        const elbow = [27, 52];
        const hand = [38, 52];
        const toe = [73, 52];
        const sh = [27.5, 39 - u * 1.0];
        const hip = [49.5, 42.5 - u * 1.4];
        const ankle = [69.5, 49.5];
        const hd = [21.5, 37.5 - u * 0.8];
        return (
          `<line class="ex-prop" x1="10" y1="53.5" x2="79" y2="53.5"/>` +
          `<line class="ex-guide" x1="28" y1="35.5" x2="70" y2="45.5" opacity="${f(0.45 + 0.45 * u)}"/>` +
          ln("ex-torso", sh, hip) +
          poly("ex-limb", [hip, ankle, toe]) +
          poly("ex-accent-limb", [sh, elbow, hand]) +
          head(hd, 3.7) +
          dot(hip, 2.4)
        );
      },
    },

    // 6. 单腿臀桥: supine on mat, shoulders & planted foot glued, raised leg locked straight with thigh
    single_leg_bridge: {
      dur: 2800,
      previewT: 0.52,
      render(t) {
        const u = wave(t, 0.40, 0.62, 0.92);
        const hd = [16, 49.5];
        const sh = [23, 51.5];
        const ankle = [55.5, 54];
        const toe = [60.5, 54];
        const hip = lp([42, 51.5], [43, 39.5], u);
        const knee = ik(hip, ankle, 14.2, 14.2, 1);
        const raisedFoot = ray(hip, knee, 27);
        return (
          `<line class="ex-prop" x1="10" y1="55" x2="78" y2="55"/>` +
          `<path class="ex-guide" d="M44 48V32M41.5 34.5L44 32l2.5 2.5"/>` +
          ln("ex-torso", sh, hip) +
          poly("ex-limb", [hip, knee, ankle, toe]) +
          ln("ex-accent-limb", hip, raisedFoot) +
          head(hd, 3.6) +
          dot(hip, 2.3)
        );
      },
    },

    // 7. 保加利亚分腿蹲: rear foot glued on bench (24, 42), front foot glued (60, 55), upright dip
    bulgarian_split: {
      dur: 2900,
      previewT: 0.50,
      render(t) {
        const u = wave(t, 0.46, 0.60, 0.94);
        const fAnkle = [60, 55];
        const fToe = [66, 55];
        const rFoot = [24, 42];
        const hip = lp([46, 30.5], [46, 41], u);
        const fKnee = ik(hip, fAnkle, 15.5, 14.5, 1);
        const rKnee = ik(hip, rFoot, 14.0, 14.0, 1);
        const sh = [hip[0] + 1, hip[1] - 13.5];
        const hd = [sh[0] + 0.5, sh[1] - 4.7];
        return (
          `<line class="ex-prop" x1="10" y1="56" x2="78" y2="56"/>` +
          `<rect class="ex-prop-fill" x="12" y="42" width="16" height="14" rx="2.5"/>` +
          `<path class="ex-guide" d="M47 7.5V14.5M44.8 12.3L47 14.5l2.2-2.2"/>` +
          poly("ex-far", [hip, rKnee, rFoot]) +
          poly("ex-accent-limb", [hip, fKnee, fAnkle, fToe]) +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, [sh[0] - 4, sh[1] + 6], [sh[0] + 1, sh[1] + 10]]) +
          head(hd, 3.9) +
          dot(fKnee, 2.0)
        );
      },
    },

    // 8. 靠墙静蹲: back & head glued to vertical wall x=25, thigh horizontal 90 deg, isometric quad pulse
    wall_sit: {
      dur: 3000,
      previewT: 0.55,
      render(t) {
        const u = wave(t, 0.30, 0.78, 0.96);
        const ankle = [51, 55];
        const toe = [57, 55];
        const hip = lp([30, 35.5], [30, 39.5], u);
        const knee = ik(hip, ankle, 21.0, 16.0, 1);
        const sh = [30, hip[1] - 15.5];
        const hd = [30, sh[1] - 4.8];
        return (
          `<line class="ex-prop" x1="25" y1="9" x2="25" y2="56"/>` +
          `<line class="ex-prop" x1="19" y1="56" x2="72" y2="56"/>` +
          `<path class="ex-guide" d="M45 43H51V49" opacity="${f(0.45 + 0.5 * u)}"/>` +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, [37, sh[1] + 6], [43, sh[1] + 11]]) +
          poly("ex-limb", [knee, ankle, toe]) +
          ln("ex-accent-limb", hip, knee, ` opacity="${f(0.7 + 0.3 * u)}"`) +
          head(hd, 3.9) +
          dot(knee, 2.1)
        );
      },
    },

    // 9. 山羊挺身: feet anchored on 45-deg Roman chair, hinges down 45 deg and lifts strictly to neutral line
    back_extension: {
      dur: 3000,
      previewT: 0.52,
      render(t) {
        const u = wave(t, 0.44, 0.62, 0.94);
        const foot = [22, 53];
        const hip = [43, 39];
        // u=0: hinged forward 42 deg below neutral; u=1: straight neutral spine (no hyperextension!)
        const ang = lerp(0.50, -0.56, u);
        const torsoLen = 19.5;
        const sh = [hip[0] + Math.cos(ang) * torsoLen, hip[1] + Math.sin(ang) * torsoLen];
        const hd = [hip[0] + Math.cos(ang) * (torsoLen + 5.0), hip[1] + Math.sin(ang) * (torsoLen + 5.0)];
        const elbow = [sh[0] - Math.sin(ang) * 5.5, sh[1] + Math.cos(ang) * 5.5];
        return (
          `<line class="ex-prop" x1="12" y1="56" x2="76" y2="56"/>` +
          `<path class="ex-prop" d="M23 55L44 40M34 47L44 55M38 37L47 42"/>` +
          `<path class="ex-guide" d="M65 44A18 18 0 0 0 60 25"/>` +
          ln("ex-limb", foot, hip) +
          ln("ex-accent-limb", hip, sh) +
          ln("ex-limb", sh, elbow) +
          head(hd, 3.8) +
          dot(hip, 2.2)
        );
      },
    },

    // 10. 死虫: supine lumbar flat on mat, TRUE alternating opposite arm & opposite leg extension
    dead_bug: {
      dur: 3600,
      previewT: 0.25,
      render(t) {
        const p = ((t % 1) + 1) % 1;
        // First half: diagonal A extends; second half: diagonal B extends
        const uA = p < 0.5 ? wave(p * 2, 0.42, 0.58, 0.94) : 0;
        const uB = p >= 0.5 ? wave((p - 0.5) * 2, 0.42, 0.58, 0.94) : 0;
        const hd = [16, 48.5];
        const sh = [27, 51];
        const hip = [50, 51];

        // Arm A (near) & Arm B (far): vertical up (27, 35) -> overhead (13, 42.5) (clear of head & mat!)
        const handA = lp([27, 35], [13, 42.5], uA);
        const handB = lp([29, 35.5], [15, 43], uB);
        // Leg A (far, paired with Arm A) & Leg B (near, paired with Arm B): tabletop -> straight (73, 47)
        const kneeA = lp([52, 38], [62, 49], uA);
        const footA = lp([63, 38], [74, 47], uA);
        const kneeB = lp([50, 38.5], [61, 49.5], uB);
        const footB = lp([61, 38.5], [73, 47.5], uB);

        return (
          `<line class="ex-prop" x1="10" y1="53.5" x2="79" y2="53.5"/>` +
          ln("ex-far", sh, handB) +
          poly("ex-far", [hip, kneeA, footA]) +
          ln("ex-torso", sh, hip) +
          ln(uA > 0.05 ? "ex-accent-limb" : "ex-limb", sh, handA) +
          poly(uB > 0.05 ? "ex-accent-limb" : "ex-limb", [hip, kneeB, footB]) +
          (uA > 0.05 ? poly("ex-accent-limb", [hip, kneeA, footA], ' opacity="0.78"') : "") +
          (uB > 0.05 ? ln("ex-accent-limb", sh, handB, ' opacity="0.78"') : "") +
          head(hd, 3.6) +
          dot([38.5, 51], 2.0)
        );
      },
    },

    // 11. 跑步机坡度快走: real alternating stride on 8% sloped deck + scrolling tread ticks, hands-free
    treadmill_incline: {
      dur: 1700,
      previewT: 0.22,
      render(t) {
        const ang = t * Math.PI * 2;
        const slopeY = (x) => 55 - (x - 14) * 0.21;
        const footAt = (phase) => {
          const s = Math.sin(phase);
          const c = Math.cos(phase);
          const fx = 42 + s * 9.5;
          const lift = Math.max(0, c) * 2.0;
          return [fx, slopeY(fx) - lift];
        };
        const bob = Math.abs(Math.sin(ang)) * -0.9;
        const hip = [41, 30.5 + bob];
        const sh = [43.5, 17.5 + bob];
        const hd = [44.5, 12.8 + bob];
        const f1 = footAt(ang);
        const f2 = footAt(ang + Math.PI);
        const k1 = ik(hip, f1, 10.2, 10.2, 1);
        const k2 = ik(hip, f2, 10.2, 10.2, 1);
        const a1 = Math.sin(ang + Math.PI) * 6.5;
        const a2 = Math.sin(ang) * 6.5;
        const e1 = [sh[0] + a1 * 0.6, sh[1] + 6.0];
        const h1 = [e1[0] + 5.2 + a1 * 0.3, e1[1] - 1];
        const e2 = [sh[0] + a2 * 0.6, sh[1] + 6.0];
        const h2 = [e2[0] + 5.2 + a2 * 0.3, e2[1] - 1];
        const bt = 1 - ((t * 2) % 1);
        const bx = 20 + bt * 38;
        const by = slopeY(bx) + 2.2;
        return (
          `<path class="ex-prop" d="M14 55L70 43.2M65 44.3L69 20L59 22"/>` +
          `<line class="ex-guide" x1="${f(bx - 5)}" y1="${f(by + 1.05)}" x2="${f(bx + 5)}" y2="${f(by - 1.05)}"/>` +
          poly("ex-far", [hip, k2, f2]) +
          poly("ex-far", [sh, e2, h2]) +
          poly("ex-accent-limb", [hip, k1, f1]) +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, e1, h1]) +
          head(hd, 3.7)
        );
      },
    },

    // 12. 椭圆机: both feet trace real elliptical orbit 180 deg apart + dual upright handles
    elliptical: {
      dur: 1850,
      previewT: 0.15,
      render(t) {
        const ang = t * Math.PI * 2;
        const hip = [41, 31];
        const sh = [42, 17.5];
        const hd = [42.5, 12.8];
        const p1 = [43 + Math.cos(ang) * 10, 49.5 + Math.sin(ang) * 3.5];
        const p2 = [43 + Math.cos(ang + Math.PI) * 10, 49.5 + Math.sin(ang + Math.PI) * 3.5];
        const k1 = ik(hip, p1, 10.8, 10.8, 1);
        const k2 = ik(hip, p2, 10.8, 10.8, 1);
        const h1Top = [57 - Math.cos(ang) * 4.5, 22];
        const h2Top = [57 - Math.cos(ang + Math.PI) * 4.5, 22];
        const e1 = ik(sh, h1Top, 8.5, 8.5, -1);
        const e2 = ik(sh, h2Top, 8.5, 8.5, -1);
        return (
          `<line class="ex-prop" x1="16" y1="56" x2="72" y2="56"/>` +
          `<ellipse class="ex-guide" cx="43" cy="49.5" rx="10" ry="3.5"/>` +
          ln("ex-prop", [60, 55], h2Top, ' opacity="0.55"') +
          poly("ex-far", [hip, k2, p2]) +
          poly("ex-far", [sh, e2, h2Top]) +
          ln("ex-prop", [60, 55], h1Top) +
          poly("ex-accent-limb", [hip, k1, p1]) +
          ln("ex-torso", hip, sh) +
          poly("ex-accent-limb", [sh, e1, h1Top]) +
          head(hd, 3.7)
        );
      },
    },

    // 13. 户外快走: flat ground alternating brisk stride + opposite arm swing
    outdoor_walk: {
      dur: 1650,
      previewT: 0.22,
      render(t) {
        const ang = t * Math.PI * 2;
        const footAt = (phase) => {
          const s = Math.sin(phase);
          const c = Math.cos(phase);
          return [44 + s * 10.5, 55 - Math.max(0, c) * 2.2];
        };
        const bob = Math.abs(Math.sin(ang)) * -1.0;
        const hip = [43, 32.5 + bob];
        const sh = [45, 19 + bob];
        const hd = [46, 14.2 + bob];
        const f1 = footAt(ang);
        const f2 = footAt(ang + Math.PI);
        const k1 = ik(hip, f1, 11.8, 11.8, 1);
        const k2 = ik(hip, f2, 11.8, 11.8, 1);
        const a1 = Math.sin(ang + Math.PI) * 7.5;
        const a2 = Math.sin(ang) * 7.5;
        const e1 = [sh[0] + a1 * 0.65, sh[1] + 6.5];
        const h1 = [e1[0] + 6 + a1 * 0.3, e1[1] - 1.5];
        const e2 = [sh[0] + a2 * 0.65, sh[1] + 6.5];
        const h2 = [e2[0] + 6 + a2 * 0.3, e2[1] - 1.5];
        return (
          `<line class="ex-prop" x1="12" y1="56" x2="76" y2="56"/>` +
          `<path class="ex-guide" d="M15 24H23M13 31H20"/>` +
          poly("ex-far", [hip, k2, f2]) +
          poly("ex-far", [sh, e2, h2]) +
          poly("ex-accent-limb", [hip, k1, f1]) +
          ln("ex-torso", hip, sh) +
          poly("ex-accent-limb", [sh, e1, h1]) +
          head(hd, 3.8)
        );
      },
    },

    // 14. 单车: stationary bike + real circular crank pedal orbit
    cycling: {
      dur: 1600,
      previewT: 0.12,
      render(t) {
        const ang = t * Math.PI * 2;
        const crank = [44, 46];
        const seat = [35, 32];
        const sh = [45, 21.5];
        const hd = [49.5, 17];
        const bar = [56, 26];
        const p1 = [crank[0] + Math.cos(ang) * 6.0, crank[1] + Math.sin(ang) * 6.0];
        const p2 = [crank[0] + Math.cos(ang + Math.PI) * 6.0, crank[1] + Math.sin(ang + Math.PI) * 6.0];
        const k1 = ik(seat, p1, 11.5, 11.5, 1);
        const k2 = ik(seat, p2, 11.5, 11.5, 1);
        return (
          `<line class="ex-prop" x1="14" y1="56" x2="74" y2="56"/>` +
          `<circle class="ex-prop" cx="28" cy="48" r="7"/>` +
          `<circle class="ex-prop" cx="60" cy="48" r="7"/>` +
          `<path class="ex-prop" d="M28 48L44 46L60 48M44 46L35 33M60 48L56 26L52 26"/>` +
          `<circle class="ex-guide" cx="44" cy="46" r="6"/>` +
          poly("ex-far", [seat, k2, p2]) +
          ln("ex-torso", seat, sh) +
          ln("ex-limb", sh, bar) +
          poly("ex-accent-limb", [seat, k1, p1]) +
          head(hd, 3.6) +
          dot(p1, 2.0)
        );
      },
    },

    // 15. 跪姿髋屈肌拉伸: 90/90 half-kneeling start -> smooth forward pelvis glide, feet & knee GLUED
    hip_flexor_stretch: {
      dur: 3400,
      previewT: 0.55,
      render(t) {
        const u = wave(t, 0.44, 0.68, 0.94);
        const fAnkle = [55.5, 55];
        const fToe = [61.5, 55];
        const rKnee = [34, 55];
        const rFoot = [20, 55];
        const hip = lp([34.5, 38.5], [43, 40.5], u);
        const fKnee = ik(hip, fAnkle, 16.0, 15.5, 1);
        const sh = [hip[0], hip[1] - 15.0];
        const hd = [sh[0], sh[1] - 4.7];
        return (
          `<line class="ex-prop" x1="12" y1="56" x2="76" y2="56"/>` +
          `<path class="ex-guide" d="M47 29H59M56.5 26.5L59 29l-2.5 2.5"/>` +
          poly("ex-limb", [hip, fKnee, fAnkle, fToe]) +
          poly("ex-accent-limb", [hip, rKnee, rFoot]) +
          ln("ex-torso", hip, sh) +
          poly("ex-limb", [sh, [sh[0] + 4, sh[1] + 8], [hip[0] + 2, hip[1] + 1]]) +
          head(hd, 3.9) +
          dot([hip[0] - 0.5, hip[1] + 3], 2.4)
        );
      },
    },

    // 16. 墙角/门框开胸拉伸: forearm GLUED to doorframe (56, 25)-(56, 13); torso leans forward opening chest
    chest_stretch: {
      dur: 3400,
      previewT: 0.55,
      render(t) {
        const u = wave(t, 0.44, 0.68, 0.94);
        const elbow = [56, 25];
        const hand = [56, 13];
        const rFoot = [31, 55];
        const fFoot = [46, 55];
        const hip = lp([38, 37], [43.5, 37], u);
        const sh = lp([39, 23], [46, 23], u);
        const hd = [sh[0] + 0.5, sh[1] - 4.8];
        const fKnee = ik(hip, fFoot, 10.5, 10.5, 1);
        const rKnee = ik(hip, rFoot, 10.5, 10.5, 1);
        return (
          `<line class="ex-prop" x1="57" y1="8" x2="57" y2="56"/>` +
          `<line class="ex-prop" x1="16" y1="56" x2="70" y2="56"/>` +
          `<path class="ex-guide" d="M44 17A12 12 0 0 1 54 22"/>` +
          poly("ex-far", [hip, rKnee, rFoot]) +
          poly("ex-limb", [hip, fKnee, fFoot]) +
          ln("ex-torso", hip, sh) +
          poly("ex-accent-limb", [sh, elbow, hand]) +
          head(hd, 3.8) +
          dot(sh, 2.3)
        );
      },
    },

    // 17. 靠墙收下巴: crisp upper-back & profile head translating horizontally back to wall (level chin!)
    chin_tuck: {
      dur: 3000,
      previewT: 0.55,
      render(t) {
        const u = wave(t, 0.40, 0.68, 0.94);
        const dx = lerp(7.5, 0, u);
        const hx = 32.5 + dx;
        const hy = 21.5;
        const neckBase = [30, 38.5];
        const neckTop = [hx - 1.2, hy + 6.0];
        const profile =
          `M ${f(hx - 5.4)} ${f(hy + 0.8)} ` +
          `A 5.8 6.1 0 1 1 ${f(hx + 5.6)} ${f(hy + 0.4)} ` +
          `L ${f(hx + 7.2)} ${f(hy + 2.4)} ` +
          `L ${f(hx + 5.2)} ${f(hy + 3.4)} ` +
          `L ${f(hx + 5.6)} ${f(hy + 5.6)} ` +
          `Q ${f(hx + 2.0)} ${f(hy + 6.5)} ${f(hx - 2.8)} ${f(hy + 5.5)} Z`;
        return (
          `<line class="ex-prop" x1="25" y1="7" x2="25" y2="57"/>` +
          `<path class="ex-torso" d="M29.5 38.5V56"/>` +
          `<path class="ex-limb" d="M30 41L39 54"/>` +
          `<path class="ex-guide" d="M61 23H47M50 20.5L47 23l3 2.5"/>` +
          ln("ex-accent-limb", neckBase, neckTop) +
          `<path class="ex-head" d="${profile}"/>` +
          dot([hx + 5.0, hy + 5.4], 1.7)
        );
      },
    },

    // 18. 靠墙天使 / 俯卧 Y-W: front view torso upright, shoulders glued (38, 25) & (50, 25), arms slide W <-> Y
    wall_angels: {
      dur: 3200,
      previewT: 0.52,
      render(t) {
        const u = wave(t, 0.44, 0.62, 0.94);
        const lSh = [38.5, 25];
        const rSh = [49.5, 25];
        // W pose (u=0): elbows tucked down (28, 32), hands up (26, 20)
        // Y pose (u=1): elbows high (31, 18), hands high V (24, 10)
        const lEl = lp([28, 32.5], [31.5, 18], u);
        const lHa = lp([25.5, 20.5], [24, 9.5], u);
        const rEl = lp([60, 32.5], [56.5, 18], u);
        const rHa = lp([62.5, 20.5], [64, 9.5], u);
        return (
          `<rect class="ex-prop-fill" x="18" y="7" width="52" height="50" rx="6" opacity="0.22"/>` +
          `<path class="ex-guide" d="M19 26V13M17 15.2L19 13l2 2.2M69 26V13M67 15.2L69 13l2 2.2"/>` +
          `<path class="ex-torso" d="M44 22V42M38.5 25H49.5"/>` +
          `<path class="ex-limb" d="M41 42L38 55M47 42L50 55"/>` +
          poly("ex-accent-limb", [lSh, lEl, lHa]) +
          poly("ex-accent-limb", [rSh, rEl, rHa]) +
          head([44, 15.5], 4.0) +
          dot(lEl, 1.9) +
          dot(rEl, 1.9)
        );
      },
    },

    // 19. 俯卧撑 (demo): hands (27, 53) & toes (72, 53) glued, IK bends elbows naturally
    push_up: {
      dur: 2600,
      previewT: 0.50,
      render(t) {
        const u = wave(t, 0.45, 0.58, 0.94);
        const hand = [27, 53];
        const toe = [72, 53];
        const sh = lp([28, 35.5], [28, 45.5], u);
        const hip = lp([50, 44], [50, 49.2], u);
        const hd = ray(hip, sh, Math.hypot(sh[0] - hip[0], sh[1] - hip[1]) + 5.2);
        const elbow = ik(sh, hand, 9.8, 9.8, 1);
        return (
          `<line class="ex-prop" x1="10" y1="54.5" x2="78" y2="54.5"/>` +
          `<path class="ex-guide" d="M35 21V31M32.8 28.8L35 31l2.2-2.2"/>` +
          ln("ex-torso", sh, hip) +
          ln("ex-limb", hip, toe) +
          poly("ex-accent-limb", [sh, elbow, hand]) +
          head(hd, 3.6) +
          dot(elbow, 1.9)
        );
      },
    },

    // 20. 弹力带划船 (demo): wall anchor (72, 28) glued, elbow drives behind ribs while pulling band
    band_row: {
      dur: 2600,
      previewT: 0.52,
      render(t) {
        const u = wave(t, 0.44, 0.60, 0.94);
        const anchor = [72, 28];
        const sh = [32, 24];
        const hip = [31, 39];
        const hand = lp([48, 28], [34, 31], u);
        const elbow = ik(sh, hand, 8.8, 8.8, -1);
        return (
          `<line class="ex-prop" x1="12" y1="56" x2="76" y2="56"/>` +
          `<line class="ex-prop" x1="72" y1="12" x2="72" y2="56"/>` +
          ln("ex-guide", hand, anchor) +
          ln("ex-torso", hip, sh) +
          `<path class="ex-limb" d="M31 39L27 55M31 39L36 55"/>` +
          poly("ex-accent-limb", [sh, elbow, hand]) +
          head([32, 18.8], 3.8) +
          dot(elbow, 2.0)
        );
      },
    },

    default: {
      dur: 3000,
      previewT: 0.5,
      render(t) {
        const u = wave(t);
        return (
          `<line class="ex-prop" x1="16" y1="55" x2="72" y2="55"/>` +
          ln("ex-torso", [44, 21 - u], [44, 38 - u]) +
          `<path class="ex-accent-limb" d="M44 ${f(25 - u)}L32 ${f(31 - u * 2)}M44 ${f(25 - u)}L56 ${f(31 - u * 2)}"/>` +
          `<path class="ex-limb" d="M44 ${f(38 - u)}L37 54M44 ${f(38 - u)}L51 54"/>` +
          head([44, 15.5 - u], 4.0)
        );
      },
    },
  };

  function renderInner(key, phase) {
    const spec = EXERCISES[key] || EXERCISES.default;
    const t = typeof phase === "number" ? phase : spec.previewT;
    return spec.render(t);
  }

  function renderSvg(nameOrKey, phase) {
    const key = EXERCISES[nameOrKey] ? nameOrKey : matchKey(nameOrKey);
    return `<svg class="ex-svg ex-k-${key}" data-ex-key="${key}" viewBox="0 0 88 64" width="88" height="64" fill="none" aria-hidden="true">${renderInner(key, phase)}</svg>`;
  }

  // ---- Single Shared Viewport-Gated Animator (0 rAF when compact/hidden/out-of-view) ----
  let observer = null;
  let rafId = null;
  let lastTick = 0;
  let startOrigin = 0;
  const visibleSvgs = new Set();
  let activeCheck = () => false;

  function prefersReducedMotion() {
    return typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function stopLoop() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  function stepFrame(now) {
    rafId = null;
    if (!activeCheck() || visibleSvgs.size === 0 || prefersReducedMotion()) return;
    if (!startOrigin) startOrigin = now;
    if (now - lastTick >= 33) {
      lastTick = now;
      const elapsed = now - startOrigin;
      for (const svg of visibleSvgs) {
        if (!svg.isConnected) {
          visibleSvgs.delete(svg);
          continue;
        }
        const key = svg.dataset.exKey || "default";
        const spec = EXERCISES[key] || EXERCISES.default;
        const phase = ((elapsed / spec.dur) + spec.previewT) % 1;
        svg.innerHTML = spec.render(phase);
      }
    }
    if (activeCheck() && visibleSvgs.size > 0) {
      rafId = requestAnimationFrame(stepFrame);
    }
  }

  function ensureLoop() {
    if (!activeCheck() || visibleSvgs.size === 0 || prefersReducedMotion()) {
      stopLoop();
      return;
    }
    if (rafId === null) {
      lastTick = 0;
      rafId = requestAnimationFrame(stepFrame);
    }
  }

  function syncAnimator(rootEl, isActiveFn) {
    activeCheck = isActiveFn || (() => false);
    if (observer) {
      observer.disconnect();
      observer = null;
    }
    visibleSvgs.clear();
    stopLoop();

    if (!activeCheck() || prefersReducedMotion()) return;
    const svgs = (rootEl || document).querySelectorAll("svg.ex-svg[data-ex-key]");
    if (!svgs.length) return;

    if (typeof IntersectionObserver !== "function" || !rootEl) {
      svgs.forEach((el) => visibleSvgs.add(el));
      ensureLoop();
      return;
    }

    observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visibleSvgs.add(entry.target);
          else visibleSvgs.delete(entry.target);
        }
        ensureLoop();
      },
      { root: rootEl, threshold: 0.08 }
    );
    svgs.forEach((el) => observer.observe(el));
  }

  function getAnimatorStats() {
    return {
      running: rafId !== null,
      visibleCount: visibleSvgs.size,
    };
  }

  // ---- Schedule-Row Exercise Resolver ----
  function _detailMentionsMove(detailLow, item) {
    const key = matchKey(item.name);
    const nameLow = String(item.name || "").toLowerCase();
    const baseName = nameLow.replace(/[（(][^）)]*[）)]/g, "").trim();
    if (baseName && detailLow.includes(baseName)) return true;
    for (const part of baseName.split(/[/／、\s]+/)) {
      if (part.length >= 2 && detailLow.includes(part)) return true;
    }
    const tokens = DETAIL_TOKENS[key] || [];
    return tokens.some((tok) => detailLow.includes(tok));
  }

  function resolveScheduleMoves(row, exercises, masked) {
    if (!row) return [];
    const planSens = row.plan_sensitive ?? row.any_sensitive;
    if (masked && planSens) return [];

    const visibleGroups = (exercises || [])
      .filter((g) => !masked || !g.sensitive)
      .map((g) => ({
        title: g.title || "",
        items: (g.items || []).filter((it) => !masked || !it.sensitive),
      }))
      .filter((g) => g.items.length > 0);

    const safeDetail = (!masked || !row.detail_sensitive) ? String(row.detail || "").trim() : "";
    const detailLow = safeDetail.toLowerCase();
    const exGroup = String(row.ex_group || "").trim();

    const picked = [];
    const seen = new Set();
    const add = (it, groupTitle) => {
      if (!seen.has(it.name)) {
        seen.add(it.name);
        picked.push({ ...it, group_title: groupTitle });
      }
    };

    let secondaryDetail = detailLow;
    if (exGroup) {
      const primary = visibleGroups.find((g) => g.title.includes(exGroup));
      if (primary) {
        const mentioned = detailLow
          ? primary.items.filter((it) => _detailMentionsMove(detailLow, it))
          : [];
        const list = mentioned.length ? mentioned : primary.items;
        list.forEach((it) => {
          add(it, primary.title);
          const base = String(it.name || "").toLowerCase().replace(/[（(][^）)]*[）)]/g, "").trim();
          if (base) secondaryDetail = secondaryDetail.split(base).join(" ");
        });
      }
    }

    if (secondaryDetail.trim()) {
      const rivalStrength = exGroup === "力量 A" ? "力量 B" : (exGroup === "力量 B" ? "力量 A" : "");
      for (const g of visibleGroups) {
        if (exGroup && g.title.includes(exGroup)) continue;
        if (rivalStrength && g.title.includes(rivalStrength)) continue;
        for (const it of g.items) {
          if (_detailMentionsMove(secondaryDetail, it)) add(it, g.title);
        }
      }
    }

    return picked;
  }

  const apiObj = {
    KEYS: Object.keys(EXERCISES).filter((k) => k !== "default"),
    matchKey,
    renderSvg,
    renderInner,
    syncAnimator,
    getAnimatorStats,
    resolveScheduleMoves,
  };

  if (typeof window !== "undefined") window.ExerciseDiagrams = apiObj;
  if (typeof module !== "undefined" && module.exports) module.exports = apiObj;
})();
