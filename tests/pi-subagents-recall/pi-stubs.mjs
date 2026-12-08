// Offline stand-ins for Pi's host modules: JSON-schema-shaped TypeBox and
// width-contract TUI helpers (ANSI-aware, one cell per code point).
const optional = Symbol("optional");
export const Type = {
  Object: (properties = {}, options = {}) => ({
    ...options,
    type: "object",
    properties,
    required: Object.keys(properties).filter((key) => !properties[key]?.[optional]),
  }),
  String: (options = {}) => ({ ...options, type: "string" }),
  Number: (options = {}) => ({ ...options, type: "number" }),
  Optional: (schema) => ({ ...schema, [optional]: true }),
};
export const keyHint = () => "";

const ANSI = /\x1b\[[0-9;]*m/g;
export const visibleWidth = (text) => Array.from(text.replace(ANSI, "")).length;
export function truncateToWidth(text, width, ellipsis = "...") {
  if (visibleWidth(text) <= width) return text;
  const mark = Array.from(ellipsis).slice(0, Math.max(0, width));
  let budget = Math.max(0, width - mark.length);
  let out = "";
  for (const token of text.split(/(\x1b\[[0-9;]*m)/)) {
    if (token.startsWith("\x1b[")) out += token;
    else for (const char of token) if (budget-- > 0) out += char;
  }
  return `${out}\x1b[0m${mark.join("")}`;
}
function wrap(line, width) {
  if (visibleWidth(line) <= width) return [line];
  const chars = Array.from(line.replace(ANSI, ""));
  const lines = [];
  for (let start = 0; start < chars.length; start += Math.max(1, width)) {
    lines.push(chars.slice(start, start + Math.max(1, width)).join("").slice(0, width));
  }
  return lines;
}
export class Text {
  constructor(text = "", paddingX = 1, paddingY = 1) {
    Object.assign(this, { text, paddingX, paddingY });
  }
  render(width) {
    const inner = Math.max(0, width - 2 * this.paddingX);
    const pad = " ".repeat(Math.min(this.paddingX, Math.floor(width / 2)));
    const blank = Array(this.paddingY).fill("");
    const body = this.text.split("\n").flatMap((line) => wrap(line, inner));
    return [...blank, ...body.map((line) => `${pad}${line}`), ...blank];
  }
}
export class Box {
  constructor(paddingX = 1, paddingY = 1, background = (text) => text) {
    Object.assign(this, { paddingX, paddingY, background, children: [] });
  }
  addChild(child) {
    this.children.push(child);
  }
  render(width) {
    const inner = Math.max(0, width - 2 * this.paddingX);
    const pad = " ".repeat(Math.min(this.paddingX, Math.floor(width / 2)));
    const blank = Array(this.paddingY).fill("");
    const body = this.children.flatMap((child) => child.render(inner));
    return [...blank, ...body.map((line) => `${pad}${line}`), ...blank].map((line) => {
      const fitted = truncateToWidth(line, width, "");
      return this.background(fitted + " ".repeat(Math.max(0, width - visibleWidth(fitted))));
    });
  }
}
