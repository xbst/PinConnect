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
  const inner = {top: -2 * gap, left: -2 * gap, right: board.width + 2 * gap,
    bottom: board.height + 2 * gap};
  const frame = {...inner};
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
      // A lone grid fully within the photo's span cannot meet an adjacent
      // bank or its links. Keep its facing edge close even if a row overhangs.
      const direct = r.item.cells && banks[side].length === 1
        && pos >= gap && pos + span(r.item.card, side) <= span(board, side) - gap;
      const face = direct ? inner[side] : frame[side];
      const port = point(side, pos + span(r.item.card, side) / 2, face);
      const origin = point(side, pos, face);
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

// Choose a grid's side from its center. A long row can touch both side
// edges while belonging above or below the board.
function sideDistance(item, board, side) {
  const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
  if (!item.cells) return depth;
  return depth + (horizontal(side) ? item.hotspot.height : item.hotspot.width) / 2;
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
      const limit = sideDistance(item, board, item.nearest) + Math.min(board.width, board.height) / 3;
      for (const side of sides) {
        if (side !== original.side && sideDistance(item, board, side) > limit) continue;
        const depth = Math.abs(edge(board, side) - edge(item.hotspot, side));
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
// Include grid frames since a lone grid may sit closer than the other banks.
function leaderPaths(routes, placements, board, stroke, reference) {
  const obstacles = [];
  for (const r of routes) {
    const {card, port} = placements[r.item.index];
    obstacles.push({owner: r, shape: [r.source, r.exit]}, {owner: r, shape: [r.exit, port]});
    for (const {x, y, width, height} of r.item.cells ? [r.item.hotspot, card] : [r.item.hotspot]) {
      obstacles.push({owner: r, shape: [{x, y}, {x: x + width, y}, {x: x + width, y: y + height}, {x, y: y + height}]});
    }
  }
  return routes.map(r => {
    const {source, exit, side} = r, port = placements[r.item.index].port;
    const start = "M" + coord(source);
    const end = "L" + coord(port);
    if (!turn(source, exit, port)) return start + end;
    const angular = start + "L" + coord(exit) + end;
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
        return start + "L" + coord(from) + "Q" + coord(exit) + " " + coord(to) + end;
      }
    }
    return angular;
  });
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
  const layout = reference ? place(routes, board) : improve(routes, board, 2 * stroke);
  if (!reference) spreadExits(routes, board, Math.max(3 * gap, 2 * stroke));
  const paths = leaderPaths(routes, layout.placements, board, stroke, reference);
  const byId = Object.create(null), grids = [];
  let x1 = 0, y1 = 0, x2 = board.width, y2 = board.height;
  for (const r of routes) {
    const {card, port} = layout.placements[r.item.index];
    x1 = Math.min(x1, card.x);
    y1 = Math.min(y1, card.y);
    x2 = Math.max(x2, card.x + card.width);
    y2 = Math.max(y2, card.y + card.height);
    const link = {side: r.side, hotspot: r.item.hotspot, card, exit: r.exit, path: paths[r.item.index],
      points: distance(r.source, r.exit) === 0 ? [r.source, port] : [r.source, r.exit, port]};
    if (r.item.cells) {
      const grid = grids.push({...link, cells: r.item.cells}) - 1;
      for (const {id, hotspot, row, column, card: local} of r.item.members) {
        byId[id] = {grid, row, column, hotspot, card: {...local, x: card.x + local.x, y: card.y + local.y}};
      }
    } else {
      byId[r.item.id] = link;
    }
  }
  const width = dimension(title.width, "title width"), height = dimension(title.height, "title height");
  const heading = {x: (board.width - width) / 2, y: y1 - (height ? gap : 0) - height, width, height};
  x1 = Math.min(x1, heading.x);
  x2 = Math.max(x2, heading.x + width);
  const pad = gap + stroke / 2;
  return {board, title: heading, byId, grids, bounds: {x: x1 - pad, y: heading.y - pad,
    width: x2 - x1 + 2 * pad, height: y2 - heading.y + 2 * pad}};
}
