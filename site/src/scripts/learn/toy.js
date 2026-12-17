// A two-dimensional toy of dataset condensation, small enough to run live in a browser tab.
// Real points in the plane, a handful of synthetic points, and a tiny network (2 -> H tanh -> C).
// The four objectives below are the real ones, written for this toy: the synthetic coordinates are
// updated by finite differences, which is exact enough with only a dozen numbers to learn.

export function rng(seed) {
  let a = seed >>> 0;
  const u = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const n = () => Math.sqrt(-2 * Math.log(u() + 1e-12)) * Math.cos(2 * Math.PI * u());
  return { u, n };
}

/** Datasets: points in roughly [-1, 1]^2. Returns {X: [[x, y]...], Y: [class...], C}. */
export const DATASETS = {
  blobs: { label: "Three clusters", C: 3 },
  moons: { label: "Two moons", C: 2 },
  rings: { label: "A ring around a core", C: 2 },
};

export function makeData(kind, perClass, seed) {
  const r = rng(seed), X = [], Y = [];
  const push = (x, y, c) => { X.push([x, y]); Y.push(c); };
  for (let i = 0; i < perClass; i++) {
    if (kind === "blobs") {
      push(-0.55 + 0.2 * r.n(), -0.35 + 0.2 * r.n(), 0);
      push(0.55 + 0.2 * r.n(), -0.35 + 0.2 * r.n(), 1);
      push(0.0 + 0.2 * r.n(), 0.55 + 0.2 * r.n(), 2);
    } else if (kind === "moons") {
      const a = Math.PI * r.u(), b = Math.PI * r.u();
      push(-0.25 + 0.6 * Math.cos(a) + 0.07 * r.n(), -0.1 + 0.6 * Math.sin(a) + 0.07 * r.n(), 0);
      push(0.25 + 0.6 * Math.cos(b + Math.PI) + 0.07 * r.n(), 0.1 + 0.6 * Math.sin(b + Math.PI) + 0.07 * r.n(), 1);
    } else {
      const a = 2 * Math.PI * r.u();
      push(0.16 * r.n(), 0.16 * r.n(), 0);
      push(0.72 * Math.cos(a) + 0.06 * r.n(), 0.72 * Math.sin(a) + 0.06 * r.n(), 1);
    }
  }
  return { X, Y, C: DATASETS[kind].C };
}

// ---- the tiny network -------------------------------------------------------------------------
export const H = 16;
const size = (C) => 2 * H + H + H * C + C;

export function initNet(C, seed) {
  const r = rng(seed), p = new Float64Array(size(C));
  for (let i = 0; i < 2 * H; i++) p[i] = 1.6 * r.n();
  for (let i = 2 * H; i < 3 * H; i++) p[i] = 0.5 * r.n();
  for (let i = 3 * H; i < 3 * H + H * C; i++) p[i] = (0.5 * r.n()) / Math.sqrt(H);
  return p;
}

function hidden(p, x, h) {
  for (let j = 0; j < H; j++) h[j] = Math.tanh(p[2 * j] * x[0] + p[2 * j + 1] * x[1] + p[2 * H + j]);
}

function probs(p, C, h, out) {
  let m = -Infinity;
  for (let c = 0; c < C; c++) {
    let s = p[3 * H + H * C + c];
    for (let j = 0; j < H; j++) s += p[3 * H + c * H + j] * h[j];
    out[c] = s;
    if (s > m) m = s;
  }
  let z = 0;
  for (let c = 0; c < C; c++) { out[c] = Math.exp(out[c] - m); z += out[c]; }
  for (let c = 0; c < C; c++) out[c] /= z;
}

/** Mean cross-entropy and its gradient with respect to the network's parameters. */
export function lossGrad(p, C, X, Y, grad) {
  const h = new Float64Array(H), q = new Float64Array(C), dh = new Float64Array(H);
  if (grad) grad.fill(0);
  let loss = 0;
  const n = X.length;
  for (let i = 0; i < n; i++) {
    hidden(p, X[i], h);
    probs(p, C, h, q);
    loss -= Math.log(q[Y[i]] + 1e-12);
    if (!grad) continue;
    dh.fill(0);
    for (let c = 0; c < C; c++) {
      const d = (q[c] - (c === Y[i] ? 1 : 0)) / n;
      grad[3 * H + H * C + c] += d;
      for (let j = 0; j < H; j++) { grad[3 * H + c * H + j] += d * h[j]; dh[j] += d * p[3 * H + c * H + j]; }
    }
    for (let j = 0; j < H; j++) {
      const g = dh[j] * (1 - h[j] * h[j]);
      grad[2 * j] += g * X[i][0]; grad[2 * j + 1] += g * X[i][1]; grad[2 * H + j] += g;
    }
  }
  return loss / n;
}

export function train(p, C, X, Y, steps, lr) {
  const g = new Float64Array(p.length);
  for (let s = 0; s < steps; s++) { lossGrad(p, C, X, Y, g); for (let i = 0; i < p.length; i++) p[i] -= lr * g[i]; }
  return p;
}

export function predict(p, C, x) {
  const h = new Float64Array(H), q = new Float64Array(C);
  hidden(p, x, h); probs(p, C, h, q);
  let b = 0;
  for (let c = 1; c < C; c++) if (q[c] > q[b]) b = c;
  return { cls: b, conf: q[b] };
}

export function accuracy(p, C, X, Y) {
  let ok = 0;
  for (let i = 0; i < X.length; i++) if (predict(p, C, X[i]).cls === Y[i]) ok++;
  return ok / X.length;
}

// ---- what a model trained on a small set can do -------------------------------------------------
export const EVAL = { steps: 300, lr: 0.5, seeds: [101, 202, 303] };

/** Train fresh networks on (X, Y) and report mean test accuracy; returns the first network too. */
export function evaluate(C, X, Y, test) {
  let acc = 0, first = null;
  for (const s of EVAL.seeds) {
    const p = train(initNet(C, s), C, X, Y, EVAL.steps, EVAL.lr);
    acc += accuracy(p, C, test.X, test.Y);
    if (!first) first = p;
  }
  return { acc: acc / EVAL.seeds.length, net: first };
}

// ---- the four objectives ------------------------------------------------------------------------
const byClass = (d) => {
  const out = Array.from({ length: d.C }, () => []);
  d.X.forEach((x, i) => out[d.Y[i]].push(x));
  return out;
};

function sample(arr, n, r) {
  const out = [];
  for (let i = 0; i < n; i++) out.push(arr[Math.floor(r.u() * arr.length)]);
  return out;
}

/** Expert trajectories for trajectory matching: networks trained on the real data, saved as they learn. */
export function experts(real, count = 3, epochs = 24, seed = 7) {
  const out = [];
  for (let k = 0; k < count; k++) {
    const p = initNet(real.C, seed + 31 * k), traj = [p.slice()];
    for (let e = 0; e < epochs; e++) { train(p, real.C, real.X, real.Y, 5, 0.5); traj.push(p.slice()); }
    out.push(traj);
  }
  return out;
}

/**
 * Build the loss of one outer step. Everything random is drawn once here, so the loss is a plain
 * function of the synthetic coordinates and finite differences are clean.
 */
export function makeLoss(method, real, syn, step, ctx) {
  const C = real.C, r = rng(9000 + step * 17), cls = ctx.cls ?? (ctx.cls = byClass(real));
  const S = (flat) => syn.Y.map((_, i) => [flat[2 * i], flat[2 * i + 1]]);

  if (method === "distribution") {
    // Match, class by class, the average feature of real and synthetic points under random networks.
    const nets = [0, 1, 2, 3].map((k) => initNet(C, 500 + step * 4 + k));
    const h = new Float64Array(H);
    const target = nets.map((p) => cls.map((pts) => {
      const m = new Float64Array(H);
      for (const x of pts) { hidden(p, x, h); for (let j = 0; j < H; j++) m[j] += h[j] / pts.length; }
      return m;
    }));
    return (flat) => {
      let loss = 0;
      nets.forEach((p, k) => {
        for (let c = 0; c < C; c++) {
          const m = new Float64Array(H); let n = 0;
          syn.Y.forEach((y, i) => { if (y === c) n++; });
          syn.Y.forEach((y, i) => {
            if (y !== c) return;
            hidden(p, [flat[2 * i], flat[2 * i + 1]], h);
            for (let j = 0; j < H; j++) m[j] += h[j] / n;
          });
          for (let j = 0; j < H; j++) loss += (m[j] - target[k][c][j]) ** 2;
        }
      });
      return loss;
    };
  }

  if (method === "gradient") {
    // Match, class by class, the gradient a network receives from real and from synthetic points.
    const nets = [0, 1].map((k) => {
      const p = initNet(C, 700 + step * 2 + k);
      return train(p, C, real.X, real.Y, Math.floor(r.u() * 6), 0.5); // a network early in training
    });
    const target = nets.map((p) => cls.map((pts, c) => {
      const g = new Float64Array(p.length);
      lossGrad(p, C, pts, pts.map(() => c), g);
      return g;
    }));
    const g = new Float64Array(size(C));
    return (flat) => {
      const pts = S(flat);
      let loss = 0;
      nets.forEach((p, k) => {
        for (let c = 0; c < C; c++) {
          const xs = pts.filter((_, i) => syn.Y[i] === c);
          lossGrad(p, C, xs, xs.map(() => c), g);
          let dot = 0, a = 0, b = 0;
          const t = target[k][c];
          for (let i = 0; i < g.length; i++) { dot += g[i] * t[i]; a += g[i] * g[i]; b += t[i] * t[i]; }
          loss += 1 - dot / (Math.sqrt(a * b) + 1e-12);
        }
      });
      return loss;
    };
  }

  if (method === "trajectory") {
    // Start where an expert was, train a few steps on the synthetic points, and land where the
    // expert was a little later.
    const ex = ctx.experts ?? (ctx.experts = experts(real));
    const traj = ex[Math.floor(r.u() * ex.length)];
    const t = Math.floor(r.u() * (traj.length - 3)), from = traj[t], to = traj[t + 2];
    let norm = 0;
    for (let i = 0; i < from.length; i++) norm += (from[i] - to[i]) ** 2;
    return (flat) => {
      const p = train(from.slice(), C, S(flat), syn.Y, 10, 0.5);
      let d = 0;
      for (let i = 0; i < p.length; i++) d += (p[i] - to[i]) ** 2;
      return d / (norm + 1e-12);
    };
  }

  // "bilevel": train a network on the synthetic points, then measure its loss on real data.
  const seeds = [900 + (step % 5), 950 + ((step * 3) % 5)];
  const batch = sample(real.X.map((x, i) => i), 90, r);
  const bx = batch.map((i) => real.X[i]), by = batch.map((i) => real.Y[i]);
  return (flat) => {
    let loss = 0;
    for (const s of seeds) loss += lossGrad(train(initNet(C, s), C, S(flat), syn.Y, 40, 0.5), C, bx, by, null);
    return loss / seeds.length;
  };
}

export const METHODS = {
  bilevel: {
    label: "Train, then test", lr: 0.03,
    what: "Train a network on the large points, measure its loss on real data, and move the points to lower that loss.",
  },
  gradient: {
    label: "Match gradients", lr: 0.03,
    what: "Give a network the real points and then the large points. Move the large points until both push its weights in the same direction.",
  },
  distribution: {
    label: "Match distributions", lr: 0.03,
    what: "Pass both sets through random networks. Move the large points until their average feature equals the real average, class by class. No network is trained.",
  },
  trajectory: {
    label: "Match trajectories", lr: 0.03,
    what: "Record how networks' weights travel while training on real data. Move the large points until a few steps on them cover the same stretch of road.",
  },
};

/** A fresh synthetic set: `ipc` points per class, started as noise near the centre or on real points. */
export function initSyn(real, ipc, seed, from = "noise") {
  const r = rng(seed), cls = byClass(real), X = [], Y = [];
  for (let c = 0; c < real.C; c++) for (let k = 0; k < ipc; k++) {
    const x = from === "real" ? cls[c][Math.floor(r.u() * cls[c].length)].slice() : [0.25 * r.n(), 0.25 * r.n()];
    X.push(x); Y.push(c);
  }
  return { X, Y, C: real.C, m: new Float64Array(X.length * 2), v: new Float64Array(X.length * 2), t: 0 };
}

/** One outer step: estimate the gradient of the loss with respect to every coordinate, then move (Adam). */
export function stepSyn(method, real, syn, ctx) {
  const flat = new Float64Array(syn.X.length * 2);
  syn.X.forEach((x, i) => { flat[2 * i] = x[0]; flat[2 * i + 1] = x[1]; });
  const loss = makeLoss(method, real, syn, syn.t, ctx), eps = 0.01, lr = METHODS[method].lr;
  const base = loss(flat);
  syn.t++;
  for (let i = 0; i < flat.length; i++) {
    const keep = flat[i];
    flat[i] = keep + eps; const up = loss(flat);
    flat[i] = keep - eps; const down = loss(flat);
    flat[i] = keep;
    const g = (up - down) / (2 * eps);
    syn.m[i] = 0.9 * syn.m[i] + 0.1 * g;
    syn.v[i] = 0.99 * syn.v[i] + 0.01 * g * g;
    const mh = syn.m[i] / (1 - 0.9 ** syn.t), vh = syn.v[i] / (1 - 0.99 ** syn.t);
    const x = keep - (lr * mh) / (Math.sqrt(vh) + 1e-8);
    syn.X[i >> 1][i & 1] = Math.max(-1.15, Math.min(1.15, x));
  }
  return base;
}
