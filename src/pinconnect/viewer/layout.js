// All distances are in scene units, independent of the DOM and camera.
const sides = ["top", "right", "bottom", "left"];
const gap = 16;
const epsilon = 1e-7;
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));
const horizontal = side => side === "top" || side === "bottom";
const along = (p, side) => horizontal(side) ? p.x : p.y;
const span = (box, side) => horizontal(side) ? box.width : box.height;
const point = (side, alongEdge, normal) => horizontal(side)
  ? {x: alongEdge, y: normal} : {x: normal, y: alongEdge};
const adjacent = side => horizontal(side) ? ["left", "right"] : ["top", "bottom"];
const outward = side => side === "left" || side === "top" ? -1 : 1;
const thickness = (box, side) => horizontal(side) ? box.height : box.width;
const distance = (a, b) => Math.hypot(b.x - a.x, b.y - a.y);

function edge(box, side) {
  switch (side) {
    case "top": return box.y;
    case "bottom": return box.y + box.height;
    case "left": return box.x;
    case "right": return box.x + box.width;
  }
}

function dimension(value, name, minimum = 0) {
  if (!Number.isFinite(value) || value < minimum) throw new RangeError("Invalid " + name);
  return value;
}

function project(box, board) {
  const unit = value => {
    if (!Number.isFinite(value)) throw new RangeError("Invalid normalized hotspot coordinate");
    return clamp(value, 0, 1);
  };
  const x1 = unit(box.x1), x2 = unit(box.x2), y1 = unit(box.y1), y2 = unit(box.y2);
  return {x: Math.min(x1, x2) * board.width, y: Math.min(y1, y2) * board.height,
    width: Math.abs(x2 - x1) * board.width, height: Math.abs(y2 - y1) * board.height};
}

function route(item, side, fraction, offset, board) {
  const box = item.hotspot;
  const at = along(box, side) + fraction * span(box, side);
  const source = point(side, at, edge(box, side));
  const depth = edge(board, side) - edge(box, side);
  const limit = span(board, side);
  const lane = Math.abs(depth) < epsilon ? at : clamp(at + offset, 0, limit);
  return {item, side, source, exit: point(side, lane, edge(board, side)), lane};
}

// Pool adjacent cards whose desired positions overlap. Subtracting the packed
// offsets turns minimum-gap placement into fitting nondecreasing translations.
// The exit controls order, but cards stay anchored to their hotspot projections.
function pack(bank) {
  bank.sort((a, b) => a.lane - b.lane || a.item.index - b.item.index);
  const blocks = [], offsets = [];
  let end = 0;
  for (const r of bank) {
    const size = span(r.item.card, r.side);
    offsets.push(end);
    const target = along(r.item.hotspot, r.side) + span(r.item.hotspot, r.side) / 2;
    const block = {sum: target - size / 2 - end, n: 1};
    while (blocks.length) {
      const last = blocks[blocks.length - 1];
      if (last.sum / last.n <= block.sum / block.n) break;
      block.sum += last.sum;
      block.n += last.n;
      blocks.pop();
    }
    blocks.push(block);
    end += size + gap;
  }
  let i = 0;
  for (const {sum, n} of blocks) {
    for (let j = 0; j < n; j++, i++) offsets[i] += sum / n;
  }
  return offsets;
}

// A conservative seed for tangled or coincident sources. Constrain all
// overhangs inside a common frame, so sorted ports and exits bound four
// disjoint trapezoids. Compact placement can then release corners safely.
function framed(routes, options) {
  const {board} = options;
  const depths = {top: 2 * gap, right: 2 * gap, bottom: 2 * gap, left: 2 * gap};
  const starts = [];
  for (const side of sides) {
    const bank = routes.filter(r => r.side === side);
    const positions = pack(bank);
    const [before, after] = adjacent(side);
    for (const [i, {item}] of bank.entries()) {
      const pos = starts[item.index] = positions[i];
      depths[before] = Math.max(depths[before], gap - pos);
      depths[after] = Math.max(depths[after], pos + span(item.card, side) + gap - span(board, side));
    }
  }
  const placements = routes.map((r, i) => destination(r, starts[i], depths[r.side], board));
  return evaluate(routes, placements, options);
}

// Signed side of a line, with tolerance expressed in world distance.
function turn(a, b, c) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const cross = dx * (c.y - a.y) - dy * (c.x - a.x);
  return Math.abs(cross) <= epsilon * (Math.abs(dx) + Math.abs(dy)) ? 0 : Math.sign(cross);
}

// Classify intersections, allowing only a shared starting point.
function conflict(a, b) {
  const p = a.source, q = a.exit, r = b.source, s = b.exit;
  const spanX = Math.min(Math.max(p.x, q.x), Math.max(r.x, s.x))
    - Math.max(Math.min(p.x, q.x), Math.min(r.x, s.x));
  const spanY = Math.min(Math.max(p.y, q.y), Math.max(r.y, s.y))
    - Math.max(Math.min(p.y, q.y), Math.min(r.y, s.y));
  if (Math.min(spanX, spanY) < -epsilon) return 0;
  const pr = turn(p, q, r), ps = turn(p, q, s);
  const rp = turn(r, s, p), rq = turn(r, s, q);
  if (pr * ps > 0 || rp * rq > 0) return 0;
  if (!(pr || ps || rp || rq) && Math.max(spanX, spanY) > epsilon) return 2; // overlap
  if (Math.abs(p.x - r.x) <= epsilon && Math.abs(p.y - r.y) <= epsilon) return 0;
  return 1; // crossing or ambiguous point contact
}

// Clip a segment against an open rectangle.
function enters({source, exit}, box, margin = 0) {
  let lo = 0, hi = 1;
  for (const [axis, size] of [["x", "width"], ["y", "height"]]) {
    const start = source[axis], delta = exit[axis] - start;
    const min = box[axis] - margin + epsilon, max = box[axis] + box[size] + margin - epsilon;
    if (min >= max) return false;
    if (Math.abs(delta) <= epsilon) {
      if (start < min || start > max) return false;
    } else {
      const u = (min - start) / delta, v = (max - start) / delta;
      lo = Math.max(lo, Math.min(u, v));
      hi = Math.min(hi, Math.max(u, v));
      if (lo >= hi) return false;
    }
  }
  return true;
}

// A narrow channel may be the only way out. Prefer clearance to
// brushing an outline, and brushing it to running along the border.
function conflicts(r, routes, clearance) {
  let crossings = 0, overlaps = 0, crowdedExits = 0, hits = 0, grazes = 0;
  for (const other of routes) {
    if (r.item === other.item) continue;
    const kind = conflict(r, other);
    if (kind === 1) crossings++;
    if (kind === 2) overlaps++;
    if (r.side === other.side && Math.abs(r.lane - other.lane) < clearance) crowdedExits++;
    if (enters(r, other.item.hotspot, 1.5)) {
      if (enters(r, other.item.hotspot)) hits++;
      else grazes += enters(r, other.item.hotspot, 0.001) ? 2 : 1;
    }
  }
  return [crossings, overlaps, hits, grazes, crowdedExits];
}

function compare(a, b) {
  for (let i = 0; i < a.length; i++) {
    if (Math.abs(a[i] - b[i]) > epsilon) return a[i] - b[i];
  }
  return 0;
}

function aimedAtPort(r, port, board) {
  const {side, source, item} = r;
  const run = along(port, side) - along(source, side);
  const normal = horizontal(side) ? "y" : "x";
  const t = (r.exit[normal] - source[normal]) / (port[normal] - source[normal]);
  const size = span(item.hotspot, side);
  const fraction = size ? (along(source, side) - along(item.hotspot, side)) / size : 0.5;
  return route(item, side, fraction, run * t, board);
}

// Choose a grid's side from its center. A long row can touch both side
// edges while belonging above or below the board.
function sideDistance(item, board, side) {
  const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
  if (!item.cells) return depth;
  return depth + thickness(item.hotspot, side) / 2;
}

function nearby(item, board, side) {
  // Keep a two-dimensional array alongside its close edge when the
  // alternative would send the grid around a more distant corner.
  const nearest = item.nearest;
  const close = s => Math.abs(edge(board, s) - edge(item.hotspot, s)) <= thickness(item.hotspot, s) / 2;
  if (item.cells?.length > 1 && item.cells[0].length > 1 && close(nearest) && !close(side)) return false;
  return sideDistance(item, board, side) <= sideDistance(item, board, item.nearest)
    + Math.min(board.width, board.height) / 3;
}

// Route on the photo before choosing overhangs. Only this leg can enter
// a hotspot. Try a few ports and exits on each nearby edge, resolving
// the most tangled links first and keeping the first equally good choice.
function alternatives(item, side, board) {
  const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
  const step = Math.max(gap, depth / 3);
  const result = [];
  for (const fraction of [0.5, 0, 1]) {
    for (const offset of [0, -gap, gap, -step, step, -depth, depth]) {
      result.push(route(item, side, fraction, offset, board));
    }
  }
  return result;
}

function escapeRoutes(routes, board, clearance) {
  for (let pass = 0; pass < 2; pass++) {
    const priority = routes.map((r, i) => ({i, cost: conflicts(r, routes, clearance)}))
      .sort((a, b) => compare(b.cost, a.cost) || a.i - b.i).slice(0, 64);
    for (const {i} of priority) {
      const {item} = routes[i];
      const score = r => [...conflicts(r, routes, clearance),
        sideDistance(item, board, r.side), distance(r.source, r.exit)];
      let cost = score(routes[i]);
      for (const side of sides) {
        if (!nearby(item, board, side)) continue;
        for (const r of alternatives(item, side, board)) {
          const next = score(r);
          if (compare(next, cost) >= 0) continue;
          cost = next;
          routes[i] = r;
        }
      }
    }
  }
}

// Spread neighboring bends without moving cards or reordering their ports.
// Try progressively smaller displacements when a hotspot or leader blocks the
// preferred lane. Sweeping both ways lets a tight group use space at either end.
function spreadExits(routes, board, clearance) {
  for (const side of sides) {
    const bank = routes.filter(r => r.side === side)
      .sort((a, b) => a.lane - b.lane || a.item.index - b.item.index);
    const limit = span(board, side);
    const normal = horizontal(side) ? "y" : "x";
    for (let pass = 0; pass < 6; pass++) {
      let changed = false;
      for (let k = 0; k < bank.length; k++) {
        const i = pass % 2 ? bank.length - 1 - k : k;
        const r = bank[i];
        if (Math.abs(r.source[normal] - r.exit[normal]) <= epsilon) continue;
        const lo = i ? bank[i - 1].lane + clearance : 0;
        const hi = i + 1 < bank.length ? bank[i + 1].lane - clearance : limit;
        const target = lo <= hi ? clamp(r.lane, lo, hi) : clamp((lo + hi) / 2, 0, limit);
        if (Math.abs(target - r.lane) < epsilon) continue;
        const cost = conflicts(r, routes, 0);
        for (const fraction of [1, 0.5, 0.25, 0.125]) {
          const lane = r.lane + (target - r.lane) * fraction;
          const trial = {...r, lane, exit: point(side, lane, edge(board, side))};
          if (compare(conflicts(trial, routes, 0), cost) > 0) continue;
          routes[r.item.index] = bank[i] = trial;
          changed = true;
          break;
        }
      }
      if (!changed) break;
    }
  }
}

// Use the closest point on the facing edge, leaving room for the
// rounded card corners and keeping the connection clear of the ends.
function destination(r, start, depth, board) {
  const {item, side, lane} = r;
  const face = edge(board, side) + outward(side) * depth;
  const size = span(item.card, side);
  const inset = Math.min(2 * gap, size / 4);
  const port = point(side, clamp(lane, start + inset, start + size - inset), face);
  const origin = point(side, start, face - (outward(side) < 0 ? thickness(item.card, side) : 0));
  return {card: {...item.card, ...origin}, port};
}

function overlaps(a, b) {
  return a.x < b.x + b.width + gap - epsilon && b.x < a.x + a.width + gap - epsilon
    && a.y < b.y + b.height + gap - epsilon && b.y < a.y + a.height + gap - epsilon;
}

// Score the same padded, titled scene that Fit consumes. A long, narrow
// rectangle wastes screen space even when its area looks inexpensive.
function evaluate(routes, placements, {board, size, stroke}) {
  let x1 = 0, y1 = 0, x2 = board.width, y2 = board.height;
  let length = 0, bends = 0, space = 0;
  for (const r of routes) {
    const {card, port} = placements[r.item.index];
    x1 = Math.min(x1, card.x);
    y1 = Math.min(y1, card.y);
    x2 = Math.max(x2, card.x + card.width);
    y2 = Math.max(y2, card.y + card.height);
    space += Math.abs((horizontal(r.side) ? port.y : port.x) - edge(board, r.side));
    length += distance(r.source, r.exit) + distance(r.exit, port);
    if (turn(r.source, r.exit, port)) bends++;
  }
  const {width, height} = size, pad = gap + stroke / 2;
  const heading = {x: (board.width - width) / 2, y: y1 - (height ? gap : 0) - height, width, height};
  x1 = Math.min(x1, heading.x);
  x2 = Math.max(x2, heading.x + width);
  const bounds = {x: x1 - pad, y: heading.y - pad, width: x2 - x1 + 2 * pad,
    height: y2 - heading.y + 2 * pad};
  // Convert linear costs to area units. Charge twice as much for empty
  // clearance as for link length, and one gutter per change of direction.
  const long = Math.max(bounds.width, bounds.height);
  const cost = bounds.width * bounds.height + long * long * 0.12
    + long * (2 * space + length + bends * gap) / 20;
  return {routes, placements, bounds, heading, cost};
}

// Check the exterior leg against the entire scene, including legs from
// adjacent sides. On-board conflicts are checked before trying a new exit.
function clear(layout, stroke, moved) {
  const {routes, placements} = layout;
  const legs = routes.map((r, i) => ({source: r.exit, exit: placements[i].port}));
  for (let i = 0; i < routes.length; i++) {
    if (moved !== undefined && i !== moved) continue;
    const a = placements[i].card;
    for (let j = 0; j < (moved === undefined ? i : routes.length); j++) {
      if (i === j) continue;
      const b = placements[j].card;
      if (overlaps(a, b) || enters(legs[i], b, stroke) || enters(legs[j], a, stroke)
          || conflict(legs[i], legs[j]) || conflict(legs[i], routes[j]) || conflict(legs[j], routes[i])) return false;
    }
  }
  return true;
}

// Fit a row within an interval while staying near its projected positions.
// Split unavoidable overhang between adjacent edges. A staggered end item
// in a second row needs a clear lane through the first one.
function fitBank(bank, extra, bias, starts) {
  const {rows, side, positions, extent, limit} = bank;
  let lo = -gap, hi = limit + gap, total = extent;
  if (extra?.side === side) {
    const size = span(extra.item.card, side);
    starts[extra.item.index] = (limit - size) / 2;
    if (extra === rows[0]) lo = extra.lane + gap;
    else hi = extra.lane - gap;
    total -= size + gap;
    bias = extra === rows[0] ? 0 : 1;
  }
  const excess = Math.max(0, total - (hi - lo));
  lo -= excess * bias;
  hi += excess * (1 - bias);
  for (const [i, r] of rows.entries()) {
    if (r === extra) continue;
    const start = starts[r.item.index] = clamp(positions[i], lo, hi - total);
    const step = span(r.item.card, side) + gap;
    lo = start + step;
    total -= step;
  }
}

// Let either axis take a contested corner. Overhangs at uncontested
// corners never push the neighboring bank away from the photo.
function arrange(routes, options, best) {
  const {board, stroke} = options;
  const banks = {};
  for (const side of sides) {
    const rows = routes.filter(r => r.side === side);
    const positions = pack(rows);
    const extent = rows.reduce((n, r) => n + span(r.item.card, side) + gap, -gap);
    const depth = rows.reduce((n, r) => Math.max(n, thickness(r.item.card, side)), 0);
    banks[side] = {side, rows, positions, extent, depth, limit: span(board, side)};
  }

  function attempt(extra, bias) {
    const starts = [], extensions = {};
    for (const side of sides) {
      const [a, b] = adjacent(side);
      const ratio = banks[a].depth / (banks[a].depth + banks[b].depth || 1);
      fitBank(banks[side], extra, bias ?? ratio, starts);
      const over = extensions[side] = {[a]: 0, [b]: 0};
      for (const {item} of banks[side].rows) {
        const start = starts[item.index];
        over[a] = Math.max(over[a], -start);
        over[b] = Math.max(over[b], start + span(item.card, side) - banks[side].limit);
      }
    }
    const setback = extra ? gap + banks[extra.side].rows.reduce((depth, r) =>
      r === extra ? depth : Math.max(depth, thickness(r.item.card, r.side)), 0) : 0;
    const depths = {};
    for (const priority of [true, false]) {
      let shared = false;
      for (const side of sides) {
        depths[side] = 2 * gap;
        for (const other of adjacent(side)) {
          if (extensions[side][other] <= gap + epsilon || extensions[other][side] <= gap + epsilon) continue;
          shared = true;
          if (horizontal(side) !== priority) depths[side] = Math.max(depths[side], gap + extensions[other][side]);
        }
      }
      const placements = routes.map((r, i) => destination(r, starts[i],
        depths[r.side] + (r === extra ? setback : 0), board));
      const layout = evaluate(routes, placements, options);
      if (layout.cost < best.cost - epsilon && clear(layout, stroke)) best = layout;
      if (!shared) break;
    }
  }

  const long = Object.values(banks).filter(b => b.extent > b.limit + 2 * gap);
  attempt(null, null);
  if (long.length) {
    for (const bias of [0, 1, 0.5]) attempt(null, bias);
    for (const {rows} of long) {
      if (rows.length < 2) continue;
      attempt(rows[0], null);
      attempt(rows[rows.length - 1], null);
    }
  }
  return best;
}

// Try free space in the current row, beside the photo and behind a shorter
// neighbor. A destination can move independently only if the complete link
// still fits. Compare full scene bounds, not just the length of this link.
function refine(best, item, side, options) {
  const {board, stroke} = options, i = item.index;
  const original = best.routes[i];
  const here = best.placements[i];
  const size = span(item.card, side);
  const at = along(item.hotspot, side) + span(item.hotspot, side) / 2;
  const limit = span(board, side);
  const projected = at - size / 2;
  const positions = new Set([projected, (limit - size) / 2, 0, limit - size]);
  const depths = new Set([2 * gap]);
  const farEdge = box => outward(side) * (edge(box, side) - edge(board, side));
  if (side === original.side) {
    positions.add(along(here.card, side));
    depths.add(farEdge(here.card) - thickness(item.card, side));
  }
  const neighbors = best.placements.filter((_, j) => i !== j);
  if (neighbors.length < 32) {
    for (const {card} of neighbors) {
      const far = farEdge(card);
      if (far <= 0) continue;
      positions.add(along(card, side) - size - gap);
      positions.add(along(card, side) + span(card, side) + gap);
      if (far > gap && far <= thickness(item.card, side) + 3 * gap) depths.add(far + gap);
    }
  }
  const exits = [];
  const clearance = Math.max(1.5 * gap, 2 * stroke);
  let cost = conflicts(original, best.routes, clearance);
  const candidate = r => {
    const score = conflicts(r, best.routes, clearance);
    if (score[4] === 0 && compare(score, cost) <= 0) return {r, score};
  };
  if (side === original.side) exits.push({r: original, score: cost});
  const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
  for (const fraction of [0.5, 0, 1]) {
    for (const offset of [0, -gap, gap, -depth / 3, depth / 3, -gap / 4, gap / 4]) {
      const exit = candidate(route(item, side, fraction, offset, board));
      if (exit) exits.push(exit);
    }
  }
  for (const d of depths) {
    for (const start of positions) {
      const box = destination({side, item, lane: at}, start, d, board);
      if (neighbors.some(p => overlaps(p.card, box.card))) continue;
      const consider = ({r, score}, p) => {
        const order = compare(score, cost);
        if (order > 0) return;
        const routes = best.routes.slice(), placements = best.placements.slice();
        routes[i] = r;
        placements[i] = p;
        const next = evaluate(routes, placements, options);
        if (order === 0 && next.cost >= best.cost - epsilon) return;
        if (clear(next, stroke, i)) {
          best = next;
          cost = score;
        }
      };
      for (const fraction of [0.5, 0, 1]) {
        const r = route(item, side, fraction, 0, board);
        const p = destination(r, start, d, board);
        const aimed = candidate(aimedAtPort(r, p.port, board));
        if (aimed) consider(aimed, p);
      }
      for (const exit of exits) consider(exit, destination(exit.r, start, d, board));
    }
  }
  return best;
}

function compact(seed, options) {
  const {board, stroke} = options;
  let best = arrange(seed.routes, options, seed);
  // Limit the joint search on unusually large boards. Every bank still
  // participates, and every link remains an obstacle for every trial.
  const budget = Math.min(40, Math.floor(800 / Math.max(1, seed.routes.length)));
  const largest = [...seed.routes].sort((a, b) => b.item.card.width * b.item.card.height -
    a.item.card.width * a.item.card.height).slice(0, budget);
  for (const {item} of largest) {
    const i = item.index;
    for (const side of sides) {
      if (side === best.routes[i].side || !nearby(item, board, side)) continue;
      const cost = conflicts(best.routes[i], best.routes, 2 * stroke);
      let found = false;
      for (const r of alternatives(item, side, board)) {
        // Straight exits can leave different ends of an array free for
        // a second row. Also try the first unobstructed oblique exit.
        if (found && r.lane !== along(r.source, side)) continue;
        const score = conflicts(r, best.routes, 2 * stroke);
        const trial = best.routes.slice();
        trial[i] = r;
        if (compare(score, cost) > 0) {
          // A corner exchange may free space that neither move could
          // reach alone. Only consider a single obstructing route.
          if (found || score[0] !== 1 || score[1] || score[2] || score[3]) continue;
          const blocker = best.routes.find(p => p.item !== item && conflict(r, p));
          const back = best.routes[i].side;
          if (blocker.side !== side || !nearby(blocker.item, board, back)) continue;
          const swap = alternatives(blocker.item, back, board).find(p =>
            conflicts(p, trial, 2 * stroke).every(n => !n));
          if (!swap) continue;
          trial[blocker.item.index] = swap;
        } else found = true;
        best = arrange(trial, options, best);
      }
    }
  }
  for (const {item} of largest) {
    for (const side of sides) {
      if (side !== best.routes[item.index].side && nearby(item, board, side)) {
        best = refine(best, item, side, options);
      }
    }
  }
  for (const {item} of largest) best = refine(best, item, best.routes[item.index].side, options);
  return best;
}

// Check the axes first, including for disjoint collinear segments, then
// the remaining edge normals of the two convex shapes.
function separated(a, b, clearance) {
  for (const axis of ["x", "y"]) {
    const u = a.map(p => p[axis]), v = b.map(p => p[axis]);
    if (Math.max(...u) + clearance < Math.min(...v) || Math.max(...v) + clearance < Math.min(...u)) return true;
  }
  for (const shape of [a, b]) {
    for (let i = 0; i < shape.length; i++) {
      const p = shape[i], q = shape[(i + 1) % shape.length];
      const nx = p.y - q.y, ny = q.x - p.x;
      if (!nx || !ny) continue;
      const project = v => nx * (v.x - p.x) + ny * (v.y - p.y);
      const u = a.map(project), v = b.map(project);
      const margin = clearance * Math.hypot(nx, ny);
      if (Math.max(...u) + margin < Math.min(...v) || Math.max(...v) + margin < Math.min(...u)) return true;
    }
  }
  return false;
}

function toward(p, q, t) {
  return {x: p.x + (q.x - p.x) * t, y: p.y + (q.y - p.y) * t};
}

const coord = p => p.x + "," + p.y;

// A circular fillet is tangent to both legs. Its two tangent points and
// the corner bound the entire arc, including on an oblique escape route.
function leader(points, radii = []) {
  const shapes = [];
  let last = points[0], path = "M" + coord(last);
  function line(p) {
    if (distance(last, p) > epsilon) {
      shapes.push([last, p]);
      path += "L" + coord(p);
    }
    last = p;
  }
  for (let i = 1; i < points.length - 1; i++) {
    const a = points[i - 1], b = points[i], c = points[i + 1];
    const sign = turn(a, b, c);
    if (!sign) continue;
    const radius = radii[i - 1];
    if (!radius) {
      line(b);
      continue;
    }
    const before = distance(a, b), after = distance(b, c);
    const cosine = ((b.x - a.x) * (c.x - b.x) + (b.y - a.y) * (c.y - b.y)) / (before * after);
    const trim = radius * Math.sqrt(Math.max(0, 1 - cosine) / Math.max(0, 1 + cosine));
    if (trim < epsilon) return null;
    if (trim >= Math.min(distance(last, b), after) - epsilon) return null;
    const from = toward(b, a, trim / before), to = toward(b, c, trim / after);
    line(from);
    if (cosine === 0) {
      // Split the bounding triangle at the 45-degree tangent. A single
      // triangle cuts across the next arc on tightly nested turns.
      const factor = Math.SQRT2 - 1;
      const q = toward(from, b, factor), t = toward(to, b, factor), half = toward(q, t, 0.5);
      shapes.push([from, q, half], [half, t, to]);
    } else shapes.push([from, b, to]);
    path += "A" + radius + "," + radius + " 0 0 " + (sign > 0 ? 1 : 0) + " " + coord(to);
    last = to;
  }
  line(points[points.length - 1]);
  return {points, path, shapes};
}

// Work in coordinates along the run and outward from the photo. Reflecting
// both axes as needed makes all eight directions the same routing problem.
function parallelLeaders(bank, side, direction, board, boxes, pitch, stroke, outer) {
  const u = p => direction * along(p, side);
  const v = p => outward(side) * ((horizontal(side) ? p.y : p.x) - edge(board, side));
  const at = (x, y) => point(side, direction * x, edge(board, side) + outward(side) * y);
  const radius = pitch * 0.75;
  const spread = (bank.length - 1) * pitch;
  const lo = Math.max(...bank.map((r, i) => v(r.source) + i * pitch)) + pitch;
  const hi = Math.min(...bank.map((r, i) => v(r.port) + i * pitch)) - pitch;
  if (lo > hi) return;
  const first = outer ? hi : clamp(spread / 2, lo, hi);
  const rows = [];
  for (let i = bank.length - 1; i >= 0; i--) {
    const r = bank[i];
    const track = first - i * pitch;
    const box = r.item.hotspot, width = span(box, side);
    const mid = direction * (along(box, side) + width / 2);
    const end = direction * (along(r.card, side) + span(r.card, side) / 2);
    const next = rows[i + 1];
    // Leave room on the preceding face for a matching bend, then work
    // outward from the innermost line. A short side exit can go around
    // another connector when the facing edge is blocked.
    const starts = [mid, mid - width / 4, mid + width / 4, u(r.source)];
    if (i) {
      const prev = bank[i - 1].item.hotspot, size = span(prev, side);
      const target = direction * (along(prev, side) + size / 2) + pitch;
      const shift = clamp(target, mid - width / 3, mid + width / 3);
      if (Math.abs(mid - target) > size / 2 && Math.abs(shift - target) <= size / 2) starts.unshift(shift);
    }
    if (next) {
      const nested = next.start - pitch;
      if (Math.abs(nested - mid) <= width / 2) starts.unshift(nested);
      else if (Math.abs(nested - mid) <= width / 2 + gap) starts.push(nested);
    }
    starts.push(mid - width / 2 - gap, mid + width / 2 + gap);
    let row;
    for (const start of starts) {
      if (start >= end || direction * start < 0 || direction * start > span(board, side)) continue;
      if (i && start <= u(bank[i - 1].source)) continue;
      if (next && (next.start - start < 2 * stroke + epsilon || end >= next.end)) continue;
      const anchor = clamp(start, mid - width / 2, mid + width / 2);
      const stub = Math.abs(start - anchor);
      if (stub && stub < 2 * stroke) continue;
      const depth = v(r.source) - (stub ? thickness(box, side) / 2 : 0);
      const points = [at(anchor, depth)];
      if (stub) points.push(at(start, depth));
      points.push(at(start, track), at(end, track), at(end, v(r.port)));
      const legs = points.slice(1).map((exit, j) => ({source: points[j], exit}));
      if (boxes.some(b => b !== box && b !== r.card && legs.some(l => enters(l, b, stroke)))) continue;
      row = {start, end, points, stub, entry: radius, leave: radius};
      break;
    }
    if (!row) return;
    rows[i] = row;
  }
  // At a nested turn both tangent points must move by the lane spacing.
  // The outer radius increases by exactly that amount, keeping one center.
  for (let i = rows.length - 2; i >= 0; i--) {
    const a = rows[i], b = rows[i + 1];
    if (Math.abs(b.start - a.start - pitch) < epsilon) a.entry = b.entry + pitch;
  }
  for (let i = 1; i < rows.length; i++) {
    const a = rows[i - 1], b = rows[i];
    if (Math.abs(b.end - a.end - pitch) < epsilon) b.leave = a.leave + pitch;
  }
  return rows.map(({points, stub, entry, leave}) =>
    leader(points, stub ? [stub * 0.75, entry, leave] : [entry, leave]));
}

function outline({x, y, width, height}) {
  return [{x, y}, {x: x + width, y}, {x: x + width, y: y + height}, {x, y: y + height}];
}

function directLeader({source, exit, port}) {
  return leader(distance(source, exit) ? [source, exit, port] : [source, port]);
}

// Order overlapping runs by their exits, from the outside of the bend in.
// Aligned links and isolated diagonals need no extra corners.
function runs(links, side) {
  const groups = [];
  for (const direction of [-1, 1]) {
    const u = p => direction * along(p, side);
    const rows = links.filter(r => r.side === side && u(r.port) - u(r.source) >= gap)
      .sort((a, b) => direction * (a.lane - b.lane));
    let indices = [];
    for (const [i, r] of rows.entries()) {
      if (!i || u(r.source) > u(rows[i - 1].port) + span(rows[i - 1].card, side)) {
        indices = [];
        groups.push({direction, indices});
      }
      indices.push(r.item.index);
    }
  }
  return groups.filter(g => g.indices.length >= 2).sort((a, b) => b.indices.length - a.indices.length);
}

function clears(shapes, obstacles, stroke) {
  return shapes.every(s => obstacles.every(o => separated(s, o, stroke)));
}

// Test the whole replacement against the final positions. A new path can
// safely cross a diagonal that is being replaced in the same pass.
function fitsRun(links, changed, stroke) {
  const boxes = links.map(r => [outline(r.item.hotspot), outline(r.card)]);
  return changed.every(i => links.every((other, j) => {
    if (i === j) return true;
    const {card, line} = links[i];
    return !overlaps(card, other.card)
      && clears(line.shapes, boxes[j], stroke)
      && clears(line.shapes, other.line.shapes, stroke)
      && clears(other.line.shapes, [boxes[i][1]], stroke);
  }));
}

// Allow a crowded row to move outward as a unit. Align the facing edges
// where possible without pushing taller cards beyond the new outer edge.
function widen(links, side, amount) {
  const axis = horizontal(side) ? "y" : "x";
  const bank = links.filter(r => r.side === side);
  const face = Math.max(...bank.map(r => outward(side) * r.port[axis])) + amount;
  const back = Math.max(...bank.map(r => outward(side) * edge(r.card, side))) + amount;
  return links.map(r => {
    if (r.side !== side) return r;
    const delta = Math.min(face, back - thickness(r.card, side)) * outward(side) - r.port[axis];
    const move = p => ({...p, [axis]: p[axis] + delta});
    const row = {...r, port: move(r.port), card: move(r.card)};
    return {...row, line: directLeader(row)};
  });
}

function alignRun(links, side, {direction, indices}, room, board, stroke) {
  const wider = room && widen(links, side, room);
  for (const pitch of [1.5 * gap, 1.25 * gap]) {
    if (pitch <= 2 * stroke) break;
    for (const trial of wider ? [links, wider] : [links]) {
      const bank = indices.map(i => trial[i]);
      const boxes = trial.flatMap(r => [r.item.hotspot, r.card]);
      for (const outer of [false, true]) {
        const group = parallelLeaders(bank, side, direction, board, boxes, pitch, stroke, outer);
        if (!group || group.some(p => !p)) continue;
        const result = trial.slice();
        for (const [j, i] of indices.entries()) {
          const line = group[j];
          // Clamping the first outside point of the orthogonal guide
          // gives the exact board exit, even at an overhanging card.
          const p = line.points.find(p => p.x < 0 || p.x > board.width || p.y < 0 || p.y > board.height);
          const exit = {x: clamp(p.x, 0, board.width), y: clamp(p.y, 0, board.height)};
          result[i] = {...trial[i], line, exit};
        }
        const changed = trial === links ? indices : links.filter(r => r.side === side).map(r => r.item.index);
        if (fitsRun(result, changed, stroke)) return result;
      }
    }
  }
  return links;
}

function leaderPaths({routes, placements, bounds}, board, stroke, reference) {
  let links = routes.map((r, i) => {
    const row = {...r, ...placements[i]};
    return {...row, line: directLeader(row)};
  });
  if (reference) return links;
  for (const side of sides) {
    // Only the largest run can widen a side, by up to one gutter per
    // leader and no more than 5% of the scene inside its outer padding.
    const budget = Math.floor((thickness(bounds, side) - 2 * gap - stroke) * 0.05 / gap);
    for (const [i, run] of runs(links, side).entries()) {
      const room = i ? 0 : gap * Math.min(run.indices.length, budget);
      links = alignRun(links, side, run, room, board, stroke);
    }
  }
  // A port just inside the preferred card inset can leave a nearly
  // straight line tilted. Slide it into alignment if the corners stay clear.
  for (const r of links) {
    if (r.line.points.length > 3) continue;
    const {side, source, port, card} = r;
    const at = along(source, side), offset = Math.abs(at - along(port, side));
    const bend = turn(source, r.exit, port);
    if (!bend && (offset < epsilon || offset > gap)) continue;
    const others = links.flatMap(q => q === r ? []
      : [outline(q.item.hotspot), outline(q.card), ...q.line.shapes]);
    const inset = Math.min(gap, span(card, side) / 4);
    if (offset <= gap && at >= along(card, side) + inset && at <= along(card, side) + span(card, side) - inset) {
      const end = point(side, at, horizontal(side) ? port.y : port.x);
      if (clears([[source, end]], others, stroke)) {
        r.exit = point(side, at, edge(board, side));
        r.port = end;
        r.line = directLeader(r);
        continue;
      }
    }
    // For a constrained escape only the area cut off by the new fillet
    // needs a further clearance check.
    if (!bend) continue;
    for (let radius = 1.5 * gap; radius >= 1; radius /= 2) {
      const trial = leader(r.line.points, [radius]);
      if (trial && clears(trial.shapes.slice(1, -1), others, stroke)) {
        r.line = trial;
        break;
      }
    }
  }
  return links;
}

// Group in photo coordinates, before card dimensions or routing can influence
// membership. A neighbor is aligned on one axis and close on the other.
// Compare the edge gap with the mean footprint along that axis.
const alignment = 0.16;
const pitchTolerance = 0.18;
const minPitch = 0.85, pairPitch = 1.55, maxPitch = 1.8;
const maxSizeRatio = 1.25;
const center = (part, axis, size) => part.hotspot[axis] + part.hotspot[size] / 2;

function neighbors(parts) {
  const pairs = [];
  const eligible = parts.filter(p => p.type && Number.isFinite(p.orientation)
    && Number.isInteger(p.pinCount) && p.hotspot.width && p.hotspot.height);
  const similar = (a, b) => Math.max(a, b) <= maxSizeRatio * Math.min(a, b) + epsilon;
  for (let i = 0; i < eligible.length; i++) {
    const a = eligible[i];
    for (let j = i + 1; j < eligible.length; j++) {
      const b = eligible[j];
      if (a.type !== b.type || (a.orientation - b.orientation) % 360 !== 0 || a.pinCount !== b.pinCount) continue;
      if (!similar(a.hotspot.width, b.hotspot.width) || !similar(a.hotspot.height, b.hotspot.height)) continue;
      const dx = Math.abs(center(a, "x", "width") - center(b, "x", "width"));
      const dy = Math.abs(center(a, "y", "height") - center(b, "y", "height"));
      const width = (a.hotspot.width + b.hotspot.width) / 2;
      const height = (a.hotspot.height + b.hotspot.height) / 2;
      const axis = dy <= alignment * height + epsilon ? "x" : dx <= alignment * width + epsilon ? "y" : null;
      if (!axis) continue;
      const pitch = axis === "x" ? dx / width : dy / height;
      if (pitch >= minPitch - epsilon && pitch <= maxPitch + epsilon) pairs.push({a, b, axis, pitch});
    }
  }
  // Preserve photo order for equal pitches despite projection roundoff.
  return pairs.sort((a, b) => compare([a.pitch], [b.pitch]));
}

// Cluster against the first center in each band so that small offsets cannot
// accumulate into a diagonal. Check the entire run for a break in pitch.
// A wider gap needs evidence of repetition, never just a single pair.
function bands(parts, axis, size) {
  const sizes = parts.map(p => p.hotspot[size]), unit = Math.min(...sizes);
  if (Math.max(...sizes) > maxSizeRatio * unit + epsilon) return;
  const at = p => center(p, axis, size);
  const lines = [];
  for (const part of [...parts].sort((a, b) => at(a) - at(b))) {
    const last = lines[lines.length - 1];
    if (!last || at(part) - at(last[0]) > alignment * unit + epsilon) lines.push([part]);
    else last.push(part);
  }
  if (lines.length === 1) return lines;
  const positions = lines.map(line => line.reduce((sum, p) => sum + at(p), 0) / line.length);
  const pitches = positions.slice(1).map((pos, i) => pos - positions[i]);
  const min = Math.min(...pitches), max = Math.max(...pitches);
  if (min < minPitch * unit - epsilon || max > (lines.length === 2 ? pairPitch : maxPitch) * unit + epsilon
      || max - min > pitchTolerance * unit + epsilon) return;
  return lines;
}

function physicalGrid(parts, all) {
  const columns = bands(parts, "x", "width"), rows = bands(parts, "y", "height");
  // Reject sparse chains that would turn a few close runs into a mostly
  // empty grid. A real hole still keeps its position in both dimensions.
  if (!columns || !rows || parts.length < 0.6 * rows.length * columns.length) return;
  const col = new Map();
  columns.forEach((line, i) => line.forEach(p => col.set(p, i)));
  const cells = rows.map(() => Array(columns.length).fill(null));
  for (const [i, row] of rows.entries()) {
    for (const part of row) {
      if (cells[i][col.get(part)]) return;
      cells[i][col.get(part)] = part;
    }
  }
  const bound = (side, extreme) => extreme(...parts.map(p => edge(p.hotspot, side)));
  const x = bound("left", Math.min), y = bound("top", Math.min);
  const right = bound("right", Math.max), bottom = bound("bottom", Math.max);
  // An unrelated part in a hole or even partly inside the proposed outline
  // makes it ambiguous. Touching edges alone are fine.
  if (all.some(p => !col.has(p) && p.hotspot.x < right - epsilon && edge(p.hotspot, "right") > x + epsilon
      && p.hotspot.y < bottom - epsilon && edge(p.hotspot, "bottom") > y + epsilon)) return;
  return {cells, hotspot: {x, y, width: right - x, height: bottom - y}};
}

// Join aligned neighbors. When a regular array has holes, an intermediate
// rectangle may include members we haven't reached yet. Test whole connected
// components first and reserve pairwise validation for the irregular leftovers.
function components(parts, pairs, validate) {
  const owner = new Map(parts.map(p => [p, [p]]));
  for (const {a, b} of pairs) {
    const left = owner.get(a), right = owner.get(b);
    if (left === right) continue;
    const merged = left.concat(right);
    if (validate && !validate(merged)) continue;
    for (const p of merged) owner.set(p, merged);
  }
  return owner;
}

function placementItems(parts) {
  const ordered = [...parts].sort((a, b) => a.hotspot.y - b.hotspot.y || a.hotspot.x - b.hotspot.x);
  const pairs = neighbors(ordered);
  const regions = components(ordered, pairs);
  // Detect breaks across parallel rows/columns, even when the row adjoining
  // a gap lacks one of the neighbors that demonstrates the usual pitch.
  const shortest = new Map();
  for (const {a, axis, pitch} of pairs) {
    const region = regions.get(a);
    if (!shortest.has(region)) shortest.set(region, {x: Infinity, y: Infinity});
    const step = shortest.get(region);
    step[axis] = Math.min(step[axis], pitch);
  }
  const tight = pairs.filter(({a, axis, pitch}) =>
    pitch <= shortest.get(regions.get(a))[axis] + pitchTolerance + epsilon);
  const groups = components(ordered, tight);
  const result = [], remaining = new Set();
  for (const group of new Set(groups.values())) {
    const grid = group.length > 1 && physicalGrid(group, parts);
    if (grid) result.push(measureGrid(grid));
    else for (const p of group) remaining.add(p);
  }
  const rest = pairs.filter(({a, b}) => remaining.has(a) && remaining.has(b));
  const split = components([...remaining], rest, group => physicalGrid(group, parts));
  for (const group of new Set(split.values())) {
    result.push(group.length === 1 ? group[0] : measureGrid(physicalGrid(group, parts)));
  }
  return result;
}

function measureGrid({cells, hotspot}) {
  const inset = 10, gutter = 8;
  const widths = cells[0].map((_, i) => Math.max(...cells.map(row => row[i]?.card.width ?? 0)));
  const heights = cells.map(row => Math.max(...row.map(p => p?.card.height ?? 0)));
  const members = [];
  let y = inset;
  for (const [row, line] of cells.entries()) {
    let x = inset;
    for (const [column, part] of line.entries()) {
      if (part) {
        const {width, height} = part.card;
        members.push({id: part.id, hotspot: part.hotspot, row, column, card: {
          x: x + (widths[column] - width) / 2, y: y + (heights[row] - height) / 2, width, height}});
      }
      x += widths[column] + gutter;
    }
    y += heights[row] + gutter;
  }
  const width = widths.reduce((sum, w) => sum + w + gutter, 2 * inset - gutter);
  return {hotspot, card: {width, height: y + inset - gutter}, members,
    cells: cells.map(row => row.map(p => p?.id ?? null))};
}

/**
 * Measure in world units using the image's pixel dimensions and uniform scale.
 * Each connector supplies id, normalized hotspot corners, measured card size,
 * and (for grouping) type, orientation in degrees and effective pinCount.
 *
 * byId always holds individual world-space hotspots and cards. A single has
 * its own route. A grouped member has grid, row and column indices instead.
 * grids[grid] owns the two frames (hotspot and card), the route, and a matrix
 * of IDs with null vacancies. Fit and export use the same full-scene bounds.
 */
export function layoutDiagram({board: image, scale = 1, connectors, title = {width: 0, height: 0},
  strokeWidth = 2}, {reference = false} = {}) {
  dimension(scale, "scale", Number.MIN_VALUE);
  const board = {x: 0, y: 0, scale,
    width: dimension(image.width, "image width", Number.MIN_VALUE) * scale,
    height: dimension(image.height, "image height", Number.MIN_VALUE) * scale};
  dimension(board.width, "scaled image width", Number.MIN_VALUE);
  dimension(board.height, "scaled image height", Number.MIN_VALUE);
  const ids = new Set();
  const parts = connectors.map(({id, hotspot, card, type, orientation, pinCount}) => {
    if (typeof id !== "string" || ids.has(id)) throw new TypeError("Expected unique string connector IDs");
    ids.add(id);
    dimension(card.width, "card width", Number.MIN_VALUE);
    dimension(card.height, "card height", Number.MIN_VALUE);
    return {id, hotspot: project(hotspot, board), card, type, orientation, pinCount};
  });
  const routes = placementItems(parts).map((item, index) => {
    const depth = side => sideDistance(item, board, side);
    const nearest = sides.reduce((a, b) => depth(b) < depth(a) ? b : a);
    return route({...item, index, nearest}, nearest, 0.5, 0, board);
  });
  const stroke = dimension(strokeWidth, "stroke width");
  const size = {width: dimension(title.width, "title width"), height: dimension(title.height, "title height")};
  const options = {board, size, stroke};
  if (!reference) {
    escapeRoutes(routes, board, 2 * stroke);
    spreadExits(routes, board, Math.max(3 * gap, 2 * stroke));
  }
  const seed = framed(routes, options);
  const layout = reference ? seed : compact(seed, options);
  const links = leaderPaths(layout, board, stroke, reference);
  const byId = Object.create(null), grids = [];
  for (const r of links) {
    const {card, line: {path, points}} = r;
    const link = {side: r.side, hotspot: r.item.hotspot, card, exit: r.exit, path, points};
    if (r.item.cells) {
      const grid = grids.push({...link, cells: r.item.cells}) - 1;
      for (const {id, hotspot, row, column, card: local} of r.item.members) {
        byId[id] = {grid, row, column, hotspot, card: {...local, x: card.x + local.x, y: card.y + local.y}};
      }
    } else {
      byId[r.item.id] = link;
    }
  }
  const {heading, bounds} = evaluate(layout.routes, links, options);
  return {board, title: heading, byId, grids, bounds};
}
