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

// The inner card edges form an enclosing frame. Each bank faces a disjoint
// trapezoid between that frame and the photo. Matching exits and ports in
// sorted order keeps every exterior segment inside its own bank's trapezoid.
function place(routes, board) {
  const frame = {top: -2 * gap, left: -2 * gap, right: board.width + 2 * gap,
    bottom: board.height + 2 * gap};
  const banks = {top: [], right: [], bottom: [], left: []};
  for (const r of routes) banks[r.side].push(r);
  const offsets = {};
  for (const side of sides) {
    const bank = banks[side];
    if (!bank.length) continue;
    const pos = offsets[side] = pack(bank);
    const last = bank.length - 1, size = bank[last].item.card;
    if (horizontal(side)) {
      frame.left = Math.min(frame.left, pos[0] - gap);
      frame.right = Math.max(frame.right, pos[last] + size.width + gap);
    } else {
      frame.top = Math.min(frame.top, pos[0] - gap);
      frame.bottom = Math.max(frame.bottom, pos[last] + size.height + gap);
    }
  }
  const placements = new Array(routes.length);
  let bends = 0, length = 0;
  for (const side of sides) {
    banks[side].forEach((r, i) => {
      const {width, height} = r.item.card, pos = offsets[side][i];
      const port = point(side, pos + span(r.item.card, side) / 2, frame[side]);
      const origin = point(side, pos, frame[side]);
      if (side === "left") origin.x -= width;
      if (side === "top") origin.y -= height;
      placements[r.item.index] = {card: {...origin, width, height}, port};
      bends += turn(r.source, r.exit, port) !== 0 ? 1 : 0;
      length += distance(r.source, r.exit) + distance(r.exit, port);
    });
  }
  return {placements, bends, length};
}

// Signed side of a line, with tolerance expressed in world distance.
function turn(a, b, c) {
  const dx = b.x - a.x, dy = b.y - a.y;
  const cross = dx * (c.y - a.y) - dy * (c.x - a.x);
  return Math.abs(cross) <= epsilon * (Math.abs(dx) + Math.abs(dy)) ? 0 : Math.sign(cross);
}

// Exterior segments cannot cross other banks, cards, or each other. All
// possible leader conflicts (including coincident edge exits) are on the photo.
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

// Clip the source-to-edge segment against the open interior of a hotspot.
function enters({source, exit}, box) {
  let lo = 0, hi = 1;
  for (const [axis, size] of [["x", "width"], ["y", "height"]]) {
    const start = source[axis], delta = exit[axis] - start;
    const min = box[axis] + epsilon, max = box[axis] + box[size] - epsilon;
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

function conflicts(r, routes, clearance) {
  let crossings = 0, overlaps = 0, crowdedExits = 0, hits = 0;
  for (const other of routes) {
    if (r.item === other.item) continue;
    const kind = conflict(r, other);
    if (kind === 1) crossings++;
    if (kind === 2) overlaps++;
    if (r.side === other.side && Math.abs(r.lane - other.lane) < clearance) crowdedExits++;
    if (enters(r, other.item.hotspot)) hits++;
  }
  return [crossings, overlaps, crowdedExits, hits];
}

// The local conflict score is a prefix of the full score (which ends in total
// bends and length). Repacking cannot affect conflicts between untouched paths.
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

function improve(routes, board, clearance) {
  let layout = place(routes, board);
  // Bound both the number of sweeps and the repair budget on very large boards.
  // Work on the most tangled paths first. Equal scores keep the earlier route.
  for (let pass = 0; pass < 2; pass++) {
    let changed = false;
    const priority = routes.map((r, i) => ({i, cost: conflicts(r, routes, clearance)}))
      .sort((a, b) => compare(b.cost, a.cost) || a.i - b.i).slice(0, 64);
    for (const {i} of priority) {
      const original = routes[i], item = original.item;
      let best = original;
      let cost = [...conflicts(original, routes, clearance), layout.bends, layout.length];
      const consider = candidate => {
        const local = conflicts(candidate, routes, clearance);
        if (compare(local, cost) > 0) return;
        routes[i] = candidate;
        const attempt = place(routes, board);
        const score = [...local, attempt.bends, attempt.length];
        if (compare(score, cost) < 0) {
          best = candidate;
          layout = attempt;
          cost = score;
        }
        routes[i] = best;
      };
      consider(aimedAtPort(best, layout.placements[i].port, board));
      for (const side of sides) {
        const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
        const nearest = Math.abs(edge(board, item.nearest) - edge(item.hotspot, item.nearest));
        if (depth > nearest + Math.min(board.width, board.height) / 3 && side !== original.side) continue;
        // Moving the exit past a neighboring exit also exchanges their card order.
        const step = Math.max(gap, depth / 3);
        for (const fraction of [0.5, 0, 1]) {
          for (const offset of [0, -gap, gap, -step, step, -depth, depth]) {
            consider(route(item, side, fraction, offset, board));
          }
        }
      }
      // Try a straight shot to the current port. Repack and rescore since the
      // projected exit may move the card or change its neighbors.
      consider(aimedAtPort(best, layout.placements[i].port, board));
      changed ||= best !== original;
    }
    if (!changed) break;
  }
  return layout;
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

// Two convex shapes are separated if their projections onto an edge normal
// are disjoint. This also works for a segment or a point against a triangle.
function separated(a, b, clearance) {
  for (const shape of [a, b]) {
    for (let i = 0; i < shape.length; i++) {
      const p = shape[i], q = shape[(i + 1) % shape.length];
      const nx = p.y - q.y, ny = q.x - p.x;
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

// A quadratic stays in the triangle of its endpoints and control point.
// Reserve that region against other leaders, their bends and the hotspots.
// Cards lie outside the enclosing frame, so the triangle cannot enter a card.
function leaderPrefixes(routes, placements, board, stroke, reference) {
  const obstacles = [];
  for (const r of routes) {
    const {x, y, width, height} = r.item.hotspot;
    obstacles.push({owner: r, shape: [r.source, r.exit]},
      {owner: r, shape: [r.exit, placements[r.item.index].port]},
      {owner: r, shape: [{x, y}, {x: x + width, y}, {x: x + width, y: y + height}, {x, y: y + height}]});
  }
  return routes.map(r => {
    const {source, exit, side} = r, port = placements[r.item.index].port;
    const start = "M" + coord(source);
    // Keep the prefix separately so a bundle can replace only the straight tail.
    const angular = {prefix: start + "L" + coord(exit), tail: exit};
    if (!turn(source, exit, port)) return {prefix: start, tail: source};
    if (reference) return angular;
    const normal = horizontal(side) ? "y" : "x";
    const inside = Math.abs(source[normal] - exit[normal]);
    const outside = Math.abs(port[normal] - exit[normal]);
    // Use the same depth on either side of the board edge. Adjacent bends
    // then fan out smoothly even when their leaders approach at different angles.
    let depth = Math.min(Math.min(board.width, board.height) / 5, 0.8 * inside, 0.8 * outside);
    for (let attempt = 0; attempt < 8 && depth > epsilon; attempt++, depth /= 2) {
      const from = toward(exit, source, depth / inside), to = toward(exit, port, depth / outside);
      const shape = [from, exit, to];
      if (obstacles.every(o => o.owner === r || separated(shape, o.shape, stroke))) {
        obstacles.push({owner: r, shape});
        return {prefix: start + "L" + coord(from) + "Q" + coord(exit) + " " + coord(to), tail: to};
      }
    }
    return angular;
  });
}

function nearby(a, b, side) {
  if (!a.item.type || a.item.type !== b.item.type || !Number.isFinite(a.item.orientation)
      || a.item.orientation !== b.item.orientation) return false;
  // Measure physical separation in connector footprints. The exits must also
  // be neighbors at that scale, even if the optimizer has displaced a lane.
  const p = a.item.hotspot, q = b.item.hotspot;
  const footprint = (Math.hypot(p.width, p.height) + Math.hypot(q.width, q.height)) / 2;
  const centers = Math.hypot(p.x - q.x + (p.width - q.width) / 2,
    p.y - q.y + (p.height - q.height) / 2);
  const cardGap = along(b.card, side) - along(a.card, side) - span(a.card, side);
  return centers > epsilon && centers <= 1.6 * footprint && b.lane - a.lane <= 2 * footprint
    && cardGap <= Math.max(gap, Math.min(span(a.card, side), span(b.card, side)) / 4) + epsilon;
}

// Work only in the open space beyond every board-edge bend. At that depth
// all exits and ports are connected by ordered straight tails. Adjacent tails
// bound a convex strip in their own bank's trapezoid. Keeping both forks
// inside it cannot introduce a crossing, a hotspot hit or a card intersection.
function tryBundle(run, cut, side, stroke) {
  const normal = horizontal(side) ? "y" : "x";
  const atCut = run.map(r => toward(r.exit, r.port, (cut - r.exit[normal]) / (r.port[normal] - r.exit[normal])));
  const last = run.length - 1;
  const near = toward(atCut[0], atCut[last], 0.5);
  const far = toward(run[0].port, run[last].port, 0.5);
  const join = toward(near, far, 0.22), split = toward(near, far, 0.72);
  // Start each branch tangent to the original tail. The controls have the
  // same depth and preserve lateral order, so the curves meet only at join.
  const controls = atCut.map((p, i) => toward(p, run[i].port, 0.08));
  const shared = distance(join, split);
  let saved = -shared;
  for (let i = 0; i < run.length; i++) {
    // Keep distinct source branches and a meaningful shared run. Count the
    // trunk just once when comparing ink with the replaced straight tails.
    if (i && along(atCut[i], side) - along(atCut[i - 1], side) < 2 * stroke + epsilon) return;
    const port = run[i].port;
    // The two control-polygon legs upper-bound the length of the quadratic.
    saved += distance(controls[i], port) - distance(controls[i], join) - distance(split, port);
  }
  if (saved > Math.max(gap, 4 * stroke)) return {atCut, controls, join, split};
}

function visibleLeaders(routes, byId, board, stroke, bundle) {
  const segments = [], junctions = [];
  const add = (members, path) => segments.push({members, path}) - 1;
  for (const side of sides) {
    const bank = routes.filter(r => r.side === side).sort((a, b) => a.lane - b.lane || a.item.index - b.item.index);
    if (!bank.length) continue;
    const normal = horizontal(side) ? "y" : "x";
    const outer = side === "top" || side === "left" ? Math.min : Math.max;
    // Include bends on the adjacent banks which may project beyond this edge.
    const cut = routes.reduce((v, r) => outer(v, r.tail[normal]), edge(board, side));
    const room = Math.abs(bank[0].port[normal] - edge(board, side))
      - Math.abs(cut - edge(board, side));
    for (let i = 0; i < bank.length;) {
      let end = i + 1, candidate;
      if (bundle && room > 2 * gap) {
        // Limit fan size so the order of branches remains apparent at each end.
        while (end < Math.min(i + 4, bank.length) && nearby(bank[end - 1], bank[end], side)) end++;
        while (end > i + 1) {
          candidate = tryBundle(bank.slice(i, end), cut, side, stroke);
          if (candidate) break;
          end--;
        }
      }
      if (candidate) {
        const {join, split, atCut, controls} = candidate;
        const members = bank.slice(i, end).map(r => r.item.id);
        const trunk = add(members, "M" + coord(join) + "L" + coord(split));
        junctions.push({...join, trunk}, {...split, trunk});
        for (let j = i; j < end; j++) {
          const r = bank[j], row = byId[r.item.id], entry = atCut[j - i];
          const prefix = r.prefix + (distance(r.tail, entry) > epsilon ? "L" + coord(entry) : "");
          const from = prefix + "Q" + coord(controls[j - i]) + " " + coord(join);
          const to = "L" + coord(r.port);
          row.segments = [add([r.item.id], from), trunk, add([r.item.id], "M" + coord(split) + to)];
          row.path = from + "L" + coord(split) + to;
          if (distance(r.exit, entry) > epsilon) row.points.splice(-1, 0, entry);
          row.points.splice(-1, 0, join, split);
        }
      } else {
        const id = bank[i].item.id, row = byId[id];
        row.segments = [add([id], row.path)];
      }
      i = end;
    }
  }
  return {segments, junctions};
}

/**
 * Lay out {id, hotspot, card} records in input order. Give the image's pixel
 * width/height, a uniform scale in world units per pixel, normalized hotspot
 * corners {x1,y1,x2,y2}, and measured {width,height} for each card and title.
 * Supply type and normalized orientation to allow bundling, or use bundle:false
 * for the individual optimized routes. Reference mode uses nearest edges alone.
 *
 * Use bounds as the full-scene SVG viewBox. Place the image in board, and the
 * title in title. Each byId[id] contains its projected hotspot, card rectangle,
 * side, routing waypoints (points and exit), and SVG path data (path) for
 * highlighting. Draw each scene.segments entry once. Its members are connector
 * IDs. byId[id].segments indexes them in source-to-card order. Each junction
 * gives the world point and the index of its shared trunk. All rectangles
 * use their top-left origin. Fitting or panning the camera needs no new layout.
 */
export function layoutDiagram({board: image, scale = 1, connectors, title = {width: 0, height: 0},
  strokeWidth = 2}, {reference = false, bundle = true} = {}) {
  dimension(scale, "scale", Number.MIN_VALUE);
  const board = {x: 0, y: 0, scale,
    width: dimension(image.width, "image width", Number.MIN_VALUE) * scale,
    height: dimension(image.height, "image height", Number.MIN_VALUE) * scale};
  const ids = new Set();
  const routes = connectors.map(({id, hotspot, card, type, orientation}, index) => {
    if (typeof id !== "string" || ids.has(id)) throw new TypeError("Expected unique string connector IDs");
    ids.add(id);
    dimension(card.width, "card width", Number.MIN_VALUE);
    dimension(card.height, "card height", Number.MIN_VALUE);
    const box = project(hotspot, board);
    const depth = side => Math.abs(edge(board, side) - edge(box, side));
    const nearest = sides.reduce((a, b) => depth(b) < depth(a) ? b : a);
    return route({id, index, hotspot: box, card, nearest, type, orientation}, nearest, 0.5, 0, board);
  });
  const stroke = dimension(strokeWidth, "stroke width");
  const layout = reference ? place(routes, board) : improve(routes, board, 2 * stroke);
  if (!reference) spreadExits(routes, board, Math.max(3 * gap, 2 * stroke));
  const prefixes = leaderPrefixes(routes, layout.placements, board, stroke, reference);
  const byId = Object.create(null);
  let x1 = 0, y1 = 0, x2 = board.width, y2 = board.height;
  for (const r of routes) {
    const {card, port} = layout.placements[r.item.index];
    x1 = Math.min(x1, card.x);
    y1 = Math.min(y1, card.y);
    x2 = Math.max(x2, card.x + card.width);
    y2 = Math.max(y2, card.y + card.height);
    Object.assign(r, prefixes[r.item.index], {card, port});
    byId[r.item.id] = {side: r.side, hotspot: r.item.hotspot, card, exit: r.exit, path: r.prefix + "L" + coord(port),
      points: distance(r.source, r.exit) === 0 ? [r.source, port] : [r.source, r.exit, port]};
  }
  const width = dimension(title.width, "title width"), height = dimension(title.height, "title height");
  const heading = {x: (board.width - width) / 2, y: y1 - (height ? gap : 0) - height, width, height};
  x1 = Math.min(x1, heading.x);
  x2 = Math.max(x2, heading.x + width);
  const pad = gap + stroke / 2;
  const leaders = visibleLeaders(routes, byId, board, stroke, bundle && !reference);
  return {board, title: heading, byId, ...leaders, bounds: {x: x1 - pad, y: heading.y - pad,
    width: x2 - x1 + 2 * pad, height: y2 - heading.y + 2 * pad}};
}
