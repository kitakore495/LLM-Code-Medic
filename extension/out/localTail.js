"use strict";
Object.defineProperty(exports, "__esModule", { value: true });
exports.sensitive = void 0;
exports.localTail = localTail;
exports.sensitive = /(?:api[_-]?key|password|secret|access_token|token|authorization)['"]?\s*[:=]|sk-[\w-]{12,}|AIza[\w-]{30,}|BEGIN .*PRIVATE KEY/i;
// Rank exact line continuations by preceding context, indentation, then proximity.
function localTail(lines, row, rankContext = true, automatic = false) {
    const line = lines[row], prefix = line.trimStart();
    if (prefix.trim().length < 4 || prefix.startsWith("#") || exports.sensitive.test(line)) {
        return "";
    }
    let best = "", score = 0, total = 0;
    const votes = new Map();
    for (let i = 0; i < lines.length; i++) {
        const raw = lines[i];
        if (i === row || raw.length > 500 || exports.sensitive.test(raw)) {
            continue;
        }
        const candidate = raw.trimStart();
        if (!candidate.startsWith(prefix)) {
            continue;
        }
        const tail = candidate.slice(prefix.length).trimEnd();
        if (!tail || tail.length > 160 || /[;\x00-\x1f\u202a-\u202e\u2066-\u2069]/.test(tail)) {
            continue;
        }
        total++;
        votes.set(tail, (votes.get(tail) ?? 0) + 1);
        let rank = 1 / (1 + Math.abs(row - i));
        if (rankContext && raw.length - candidate.length === line.length - prefix.length) {
            rank += 1;
        }
        for (let n = 1; rankContext && n <= 2 && i >= n && row >= n; n++) {
            if (lines[row - n].length > 500 || lines[i - n].length > 500) {
                break;
            }
            const previous = lines[row - n].trim();
            if (!previous || previous !== lines[i - n].trim()) {
                break;
            }
            rank += 2;
        }
        if (rank > score) {
            score = rank;
            best = tail;
        }
    }
    // Avoid noisy automatic suggestions when a common prefix has many unrelated tails.
    const support = votes.get(best) ?? 0;
    if (automatic && score < 2 && (support < 2 || 3 * support < 2 * total)) {
        return "";
    }
    return best;
}
//# sourceMappingURL=localTail.js.map