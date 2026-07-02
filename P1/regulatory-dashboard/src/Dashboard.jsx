import { useState, useEffect, useRef, useCallback } from "react";
const API = "http://localhost:8000";

const THEMES = {
  dark: {
    bg: "#0D1117",
    surface: "#161B22",
    surface2: "#1C2128",
    border: "#21262D",
    border2: "#30363D",
    text: "#E6EDF3",
    muted: "#8B949E",
    faint: "#4B5563",
    accent: "#2563EB",
    accentLo: "#7C6AF715",
    accentMd: "#7C6AF730",
    green: "#3FB950",
    greenLo: "#3FB95018",
    amber: "#D29922",
    red: "#F85149",
    redLo: "#F8514918",
    blue: "#58A6FF",
    shadow: "none",
    intelBg: "#0f1923",
    intelBorder: "#1e3a5f",
    tagBg: "#1a2744",
    tagText: "#93c5fd",
  },
  light: {
    bg: "#fbf9f8",
    surface: "#ffffff",
    surface2: "#f5f3f3",
    border: "#c4c9ac",
    border2: "#747a60",
    text: "#1b1c1c",
    muted: "#444933",
    faint: "#747a60",
    accent: "#506600",
    accentLo: "#ccff0018",
    accentMd: "#ccff0030",
    green: "#506600",
    greenLo: "#ccff0018",
    amber: "#9A6700",
    red: "#ba1a1a",
    redLo: "#ffdad618",
    blue: "#4f616e",
    shadow: "0 1px 2px rgba(0,0,0,0.04)",
    intelBg: "#f0f7e6",
    intelBorder: "#b6d47a",
    tagBg: "#e8f5c8",
    tagText: "#3a5200",
  },
};

// ── Intel field config — order & labels for the structured card ───────────────
const INTEL_FIELDS = [
  { key: "summary", label: "Summary", icon: "📋", always: true },
  { key: "obligation", label: "Obligation", icon: "⚖️" },
  { key: "deadline", label: "Deadline", icon: "📅", highlight: true },
  { key: "applies_to", label: "Applies To", icon: "🏢" },
  { key: "regulation", label: "Regulation", icon: "📜" },
  { key: "jurisdiction", label: "Jurisdiction", icon: "🌐" },
  {
    key: "action_required",
    label: "Action Required",
    icon: "✅",
    highlight: true,
  },
  { key: "penalty", label: "Penalty", icon: "⚠️" },
];

const SKIP_VALUES = new Set([
  "n/a",
  "not specified",
  "not identified",
  "not mentioned",
  "review and assess applicability",
  "",
]);

// ── Parse description: detect if it's Claude-formatted (Label: Value lines)
// or plain text, and extract structured fields from either source. ─────────────
function parseDescription(description, intel) {
  // If we have the structured intel subdocument, use it directly
  if (intel && typeof intel === "object" && intel.summary) {
    return { mode: "structured", intel };
  }

  // Otherwise try to parse "Label: Value\n" format from description
  if (!description) return { mode: "plain", text: "" };

  const lines = description.split("\n").filter(Boolean);
  const labelRe = /^([A-Za-z][A-Za-z ]{1,20}):\s*(.+)$/;
  const parsed = {};
  let matched = 0;

  for (const line of lines) {
    const m = line.match(labelRe);
    if (m) {
      const key = m[1].toLowerCase().replace(/ /g, "_");
      parsed[key] = m[2].trim();
      matched++;
    }
  }

  // If at least 3 label:value lines found, treat as structured
  if (matched >= 3) {
    return { mode: "structured", intel: parsed };
  }

  return { mode: "plain", text: description };
}

// ── IntelCard: renders structured regulatory intelligence ─────────────────────
const IntelCard = ({ description, intel, rawContent, C }) => {
  const [showRaw, setShowRaw] = useState(false);
  const parsed = parseDescription(description, intel);

  if (parsed.mode === "plain") {
    // Plain text fallback — still show nicely
    return (
      <div style={{ maxWidth: 340 }}>
        <PlainCell text={parsed.text} C={C} />
      </div>
    );
  }

  const data = parsed.intel;
  const fields = INTEL_FIELDS.filter((f) => {
    const val = (data[f.key] || "").trim();
    return f.always || (!SKIP_VALUES.has(val.toLowerCase()) && val);
  });

  return (
    <div
      style={{
        background: C.intelBg,
        border: `1px solid ${C.intelBorder}`,
        borderRadius: 8,
        overflow: "hidden",
        maxWidth: 360,
        fontSize: 11.5,
      }}
    >
      {fields.map((f, i) => {
        const val = (data[f.key] || "").trim();
        if (!val) return null;
        const isFirst = i === 0;
        const isHighlight = f.highlight;

        return (
          <div
            key={f.key}
            style={{
              padding: isFirst ? "10px 12px 8px" : "6px 12px",
              borderBottom:
                i < fields.length - 1 ? `1px solid ${C.intelBorder}40` : "none",
              background: isHighlight ? C.accentLo : "transparent",
            }}
          >
            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 6,
              }}
            >
              <span style={{ fontSize: 12, flexShrink: 0, marginTop: 1 }}>
                {f.icon}
              </span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div
                  style={{
                    color: isFirst ? C.text : C.muted,
                    fontWeight: isFirst ? 600 : 500,
                    fontSize: isFirst ? 12 : 10.5,
                    textTransform: isFirst ? "none" : "uppercase",
                    letterSpacing: isFirst ? 0 : ".4px",
                    marginBottom: 2,
                    lineHeight: 1.3,
                  }}
                >
                  {isFirst ? val : f.label}
                </div>
                {!isFirst && (
                  <div
                    style={{
                      color: isHighlight ? C.accent : C.text,
                      fontSize: 11.5,
                      lineHeight: 1.45,
                      fontWeight: isHighlight ? 600 : 400,
                    }}
                  >
                    {val}
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })}

      {rawContent && (
        <div
          style={{
            padding: "4px 12px 8px",
            borderTop: `1px solid ${C.intelBorder}40`,
          }}
        >
          <button
            onClick={() => setShowRaw((r) => !r)}
            style={{
              background: "none",
              border: "none",
              color: C.muted,
              fontSize: 10,
              cursor: "pointer",
              fontFamily: "inherit",
              padding: 0,
              textDecoration: "underline dotted",
            }}
          >
            {showRaw ? "hide raw text ▲" : "show raw text ▼"}
          </button>
          {showRaw && (
            <div
              style={{
                marginTop: 6,
                fontFamily: "monospace",
                fontSize: 10,
                color: C.muted,
                lineHeight: 1.5,
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
                maxHeight: 120,
                overflowY: "auto",
              }}
            >
              {rawContent}
            </div>
          )}
        </div>
      )}
    </div>
  );
};

// Plain text cell with expand/collapse
const PlainCell = ({ text, maxW = 280, C }) => {
  const [open, setOpen] = useState(false);
  if (!text) return <span style={{ color: C.muted }}>—</span>;
  const short = text.length > 100;
  return (
    <div
      style={{ maxWidth: maxW, cursor: short ? "pointer" : "default" }}
      onClick={() => short && setOpen((o) => !o)}
    >
      <span style={{ color: C.text, fontSize: 12, lineHeight: 1.5 }}>
        {open || !short ? text : text.slice(0, 100) + "…"}
      </span>
      {short && (
        <span style={{ color: C.accent, fontSize: 11, marginLeft: 4 }}>
          {open ? "less" : "more"}
        </span>
      )}
    </div>
  );
};

// ── tiny utility components (unchanged from original) ─────────────────────────
const Badge = ({ label, color }) => (
  <span
    style={{
      display: "inline-block",
      padding: "2px 8px",
      borderRadius: 99,
      fontSize: 11,
      fontWeight: 600,
      letterSpacing: ".4px",
      background: color + "22",
      color,
      whiteSpace: "nowrap",
    }}
  >
    {label}
  </span>
);

const StatusBadge = ({ status, C }) => {
  const map = {
    new: C.green,
    updated: C.amber,
    modified: C.amber,
    unchanged: C.muted,
  };
  return <Badge label={status ?? "—"} color={map[status] ?? C.muted} />;
};
const SourceBadge = ({ source, C }) => {
  const map = {
    html: C.blue,
    table: C.accent,
    pdf: C.red,
    xlsx: C.green,
    csv: C.green,
    docx: C.amber,
  };
  return <Badge label={source ?? "—"} color={map[source] ?? C.muted} />;
};
const OriginBadge = ({ origin, C }) => {
  const map = {
    web: { c: C.blue, l: "Web" },
    folder: { c: C.amber, l: "Folder" },
  };
  const v = map[origin] ?? { c: C.muted, l: origin ?? "—" };
  return <Badge label={v.l} color={v.c} />;
};

const Pill = ({ children, active, onClick, C, danger }) => (
  <button
    onClick={onClick}
    style={{
      padding: "6px 14px",
      borderRadius: 99,
      border: `1px solid ${danger ? C.red : active ? C.accent : C.border2}`,
      background: danger ? C.redLo : active ? C.accentMd : "transparent",
      color: danger ? C.red : active ? C.accent : C.muted,
      fontSize: 13,
      cursor: "pointer",
      transition: "all .15s",
      fontFamily: "inherit",
      display: "inline-flex",
      alignItems: "center",
      gap: 6,
      whiteSpace: "nowrap",
    }}
  >
    {children}
  </button>
);

const Input = ({
  placeholder,
  value,
  onChange,
  style = {},
  C,
  type = "text",
}) => (
  <input
    type={type}
    placeholder={placeholder}
    value={value}
    onChange={(e) => onChange(e.target.value)}
    style={{
      background: C.bg,
      border: `1px solid ${C.border2}`,
      borderRadius: 6,
      color: C.text,
      padding: "7px 10px",
      fontSize: 13,
      outline: "none",
      fontFamily: "inherit",
      width: "100%",
      colorScheme: C === THEMES.dark ? "dark" : "light",
      ...style,
    }}
  />
);

const IconBtn = ({ onClick, title, children, danger, C }) => (
  <button
    onClick={onClick}
    title={title}
    style={{
      background: "none",
      border: "none",
      cursor: "pointer",
      padding: "3px 6px",
      color: danger ? C.red : C.muted,
      fontSize: 16,
      lineHeight: 1,
      borderRadius: 4,
      transition: "color .15s",
    }}
  >
    {children}
  </button>
);

const Checkbox = ({ checked, onChange, C }) => (
  <input
    type="checkbox"
    checked={checked}
    onChange={(e) => onChange(e.target.checked)}
    style={{ width: 16, height: 16, cursor: "pointer", accentColor: C.accent }}
  />
);

const LinkCell = ({ href, isLocal, C }) => {
  if (!href) return <span style={{ color: C.muted }}>—</span>;
  if (isLocal || href === "local_folder" || !href.startsWith("http")) {
    return (
      <span
        style={{
          fontFamily: "monospace",
          fontSize: 11.5,
          color: C.muted,
          maxWidth: 200,
          display: "block",
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: "nowrap",
        }}
        title={href}
      >
        {href}
      </span>
    );
  }
  const display = href.replace(/^https?:\/\//, "").slice(0, 40);
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener"
      style={{
        color: C.accent,
        fontSize: 12,
        textDecoration: "none",
        maxWidth: 200,
        display: "block",
        overflow: "hidden",
        textOverflow: "ellipsis",
        whiteSpace: "nowrap",
      }}
    >
      {display}
      {href.length > 40 ? "…" : ""}
    </a>
  );
};

// ── table primitives ───────────────────────────────────────────────────────────
const TH = ({ children, C, center }) => (
  <th
    style={{
      padding: "8px 12px",
      textAlign: center ? "center" : "left",
      fontSize: 11,
      fontWeight: 600,
      color: C.muted,
      textTransform: "uppercase",
      letterSpacing: ".6px",
      borderBottom: `1px solid ${C.border}`,
      whiteSpace: "nowrap",
      position: "sticky",
      top: 0,
      background: C.surface,
      zIndex: 1,
    }}
  >
    {children}
  </th>
);

const TD = ({ children, center, C }) => (
  <td
    style={{
      padding: "8px 12px",
      borderBottom: `1px solid ${C.border}`,
      verticalAlign: "top",
      textAlign: center ? "center" : "left",
    }}
  >
    {children}
  </td>
);

// ── HTML/Table findings table ─────────────────────────────────────────────────
const HtmlTable = ({ rows, C, selected, onToggle, onToggleAll }) => {
  if (!rows.length)
    return (
      <div style={{ textAlign: "center", padding: "48px 0", color: C.muted }}>
        No HTML / table findings yet. Run a crawl to see results.
      </div>
    );
  const allChecked = rows.length > 0 && rows.every((r) => selected.has(r._id));
  return (
    <div style={{ overflowX: "auto" }}>
      <table
        style={{ borderCollapse: "collapse", width: "100%", fontSize: 12 }}
      >
        <thead>
          <tr>
            <TH C={C} center>
              <Checkbox
                checked={allChecked}
                onChange={() => onToggleAll(rows)}
                C={C}
              />
            </TH>
            {[
              "#",
              "Crawl ID",
              "Timestamp",
              "Keyword",
              "Status",
              "Source",
              "Tag",
              "Table",
              "Row",
              "Source URL",
              "URL",
              "Parent URL",
              "Intelligence",
            ].map((h) => (
              <TH key={h} C={C}>
                {h}
              </TH>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const isSelected = selected.has(r._id);
            return (
              <tr
                key={r._id}
                style={{
                  background: isSelected
                    ? C.accentLo
                    : i % 2 === 0
                      ? "transparent"
                      : C.surface2,
                }}
              >
                <TD center C={C}>
                  <Checkbox
                    checked={isSelected}
                    onChange={() => onToggle(r._id)}
                    C={C}
                  />
                </TD>
                <TD center C={C}>
                  <span style={{ color: C.muted, fontSize: 11 }}>{i + 1}</span>
                </TD>
                <TD C={C}>
                  <span
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      color: C.muted,
                    }}
                  >
                    {r.crawl_id}
                  </span>
                </TD>
                <TD C={C}>
                  <span
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      color: C.muted,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {r.timestamp}
                  </span>
                </TD>
                <TD C={C}>
                  <Badge label={r.keyword} color={C.accent} />
                </TD>
                <TD C={C}>
                  <StatusBadge status={r.status} C={C} />
                </TD>
                <TD C={C}>
                  <SourceBadge source={r.source} C={C} />
                </TD>
                <TD C={C}>
                  <code
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      background: C.surface2,
                      color: C.text,
                      padding: "3px 8px",
                      borderRadius: 4,
                      display: "inline-block",
                    }}
                  >
                    {`<${r.tag}>` ?? "—"}
                  </code>
                </TD>
                <TD center C={C}>
                  <span style={{ color: C.muted }}>{r.table_no ?? "—"}</span>
                </TD>
                <TD center C={C}>
                  <span style={{ color: C.muted }}>{r.row_no ?? "—"}</span>
                </TD>
                <TD C={C}>
                  <LinkCell href={r.source_url} C={C} />
                </TD>
                <TD C={C}>
                  <LinkCell href={r.searched_url} C={C} />
                </TD>
                <TD C={C}>
                  <LinkCell href={r.parent_url} C={C} />
                </TD>
                {/* ── ENRICHED DESCRIPTION ── */}
                <TD C={C}>
                  <IntelCard
                    description={r.description}
                    intel={r.intel}
                    rawContent={r.raw_content}
                    C={C}
                  />
                </TD>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

// ── File findings table ────────────────────────────────────────────────────────
const FileTable = ({ rows, C, selected, onToggle, onToggleAll }) => {
  if (!rows.length)
    return (
      <div style={{ textAlign: "center", padding: "48px 0", color: C.muted }}>
        No file findings yet. Crawl a site or scan a folder with PDFs, Excel, or
        Word files.
      </div>
    );
  const extLabel = (url) => (url || "").split(".").pop().toUpperCase();
  const allChecked = rows.length > 0 && rows.every((r) => selected.has(r._id));
  return (
    <div style={{ overflowX: "auto" }}>
      <table
        style={{ borderCollapse: "collapse", width: "100%", fontSize: 12 }}
      >
        <thead>
          <tr>
            <TH C={C} center>
              <Checkbox
                checked={allChecked}
                onChange={() => onToggleAll(rows)}
                C={C}
              />
            </TH>
            {[
              "#",
              "Crawl ID",
              "Timestamp",
              "Keyword",
              "Status",
              "Origin",
              "File",
              "Source URL",
              "File URL / Path",
              "Location",
              "Row",
              "Intelligence",
            ].map((h) => (
              <TH key={h} C={C}>
                {h}
              </TH>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const isSelected = selected.has(r._id);
            return (
              <tr
                key={r._id}
                style={{
                  background: isSelected
                    ? C.accentLo
                    : i % 2 === 0
                      ? "transparent"
                      : C.surface2,
                }}
              >
                <TD center C={C}>
                  <Checkbox
                    checked={isSelected}
                    onChange={() => onToggle(r._id)}
                    C={C}
                  />
                </TD>
                <TD center C={C}>
                  <span style={{ color: C.muted, fontSize: 11 }}>{i + 1}</span>
                </TD>
                <TD C={C}>
                  <span
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      color: C.muted,
                    }}
                  >
                    {r.crawl_id}
                  </span>
                </TD>
                <TD C={C}>
                  <span
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      color: C.muted,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {r.timestamp}
                  </span>
                </TD>
                <TD C={C}>
                  <Badge label={r.keyword} color={C.accent} />
                </TD>
                <TD C={C}>
                  <StatusBadge status={r.status} C={C} />
                </TD>
                <TD C={C}>
                  <OriginBadge origin={r.origin} C={C} />
                </TD>
                <TD center C={C}>
                  <span
                    style={{
                      fontSize: 10,
                      fontWeight: 700,
                      color: C.muted,
                      fontFamily: "monospace",
                    }}
                  >
                    {extLabel(r.file_url)}
                  </span>
                </TD>
                <TD C={C}>
                  <LinkCell
                    href={r.source_url}
                    isLocal={r.origin === "folder"}
                    C={C}
                  />
                </TD>
                <TD C={C}>
                  <LinkCell
                    href={r.file_url}
                    isLocal={r.origin === "folder"}
                    C={C}
                  />
                </TD>
                <TD C={C}>
                  <span
                    style={{
                      fontFamily: "monospace",
                      fontSize: 11,
                      background: C.accentLo,
                      color: C.accent,
                      padding: "2px 6px",
                      borderRadius: 4,
                    }}
                  >
                    {r.page_or_sheet ?? "—"}
                  </span>
                </TD>
                <TD center C={C}>
                  <span style={{ color: C.muted }}>{r.row_no ?? "—"}</span>
                </TD>
                {/* ── ENRICHED DESCRIPTION ── */}
                <TD C={C}>
                  <IntelCard
                    description={r.description}
                    intel={r.intel}
                    rawContent={r.raw_content}
                    C={C}
                  />
                </TD>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

// ── CrawlStrip ────────────────────────────────────────────────────────────────
const CrawlStrip = ({ crawlId, onDone, C, onFilterUrl }) => {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    if (!crawlId) return;
    setInfo(null);
    const iv = setInterval(async () => {
      try {
        const r = await fetch(`${API}/crawl-status/${crawlId}`);
        const d = await r.json();
        setInfo(d);
        if (d.status === "done" || d.status === "error") {
          clearInterval(iv);
          onDone?.();
        }
      } catch {}
    }, 1500);
    return () => clearInterval(iv);
  }, [crawlId]);

  if (!info) return null;
  const running = info.status === "running";
  const color =
    info.status === "error"
      ? C.red
      : info.status === "done"
        ? C.green
        : C.amber;
  const isFolder = info.type === "folder";

  return (
    <div
      style={{
        background: color + "12",
        border: `1px solid ${color}40`,
        borderRadius: 8,
        padding: "10px 16px",
        marginBottom: 12,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "center",
          gap: 12,
          flexWrap: "wrap",
        }}
      >
        {running && (
          <span
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              background: color,
              display: "inline-block",
              animation: "pulse 1s infinite",
            }}
          />
        )}
        <span style={{ color, fontSize: 13, fontWeight: 600 }}>
          {info.status === "done" &&
            `Done — ${info.total_findings ?? 0} findings`}
          {info.status === "error" && `Error: ${info.error}`}
          {info.status === "running" &&
            `${isFolder ? "Scanning folder" : "Crawling"}… ${info.pages_visited ?? 0} ${isFolder ? "files" : "pages"} processed`}
        </span>
        {running && info.current_url && (
          <span
            style={{
              color: C.muted,
              fontSize: 12,
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              maxWidth: 360,
            }}
          >
            {info.current_url}
          </span>
        )}
        <span
          style={{
            marginLeft: "auto",
            fontFamily: "monospace",
            fontSize: 11,
            color: C.muted,
          }}
        >
          {crawlId}
        </span>
      </div>
      {!isFolder && info.urls?.length > 0 && (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: 4,
            marginTop: 10,
          }}
        >
          {info.urls.map((u, i) => {
            const uColor =
              u.status === "done"
                ? C.green
                : u.status === "in_progress"
                  ? C.amber
                  : C.muted;
            return (
              <div
                key={i}
                onClick={() => u.status === "done" && onFilterUrl?.(u.url)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 8,
                  cursor: u.status === "done" ? "pointer" : "default",
                  padding: "2px 4px",
                  borderRadius: 4,
                }}
              >
                <span
                  style={{
                    width: 7,
                    height: 7,
                    borderRadius: "50%",
                    background: uColor,
                    display: "inline-block",
                    flexShrink: 0,
                    animation:
                      u.status === "in_progress" ? "pulse 1s infinite" : "none",
                  }}
                />
                <span
                  style={{
                    fontSize: 12,
                    color: uColor,
                    fontFamily: "monospace",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {u.status === "done" ? "✓ " : ""}
                  {u.url}
                </span>
                {u.status === "done" && (
                  <span
                    style={{
                      color: C.green,
                      fontSize: 11,
                      marginLeft: "auto",
                      flexShrink: 0,
                    }}
                  >
                    {u.findings_count} found · filter →
                  </span>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};

// ── keyword helpers ────────────────────────────────────────────────────────────
const KeywordList = ({
  keywords,
  onAdd,
  onRemove,
  onChange,
  C,
  placeholder = "keyword",
}) => (
  <>
    {keywords.map((kw, i) => (
      <div key={i} style={{ display: "flex", gap: 6, marginBottom: 6 }}>
        <Input
          placeholder={`${placeholder} ${i + 1}`}
          value={kw}
          onChange={(v) => onChange(i, v)}
          C={C}
        />
        {keywords.length > 1 && (
          <IconBtn onClick={() => onRemove(i)} danger title="Remove" C={C}>
            ✕
          </IconBtn>
        )}
      </div>
    ))}
    <button
      onClick={onAdd}
      style={{
        background: "none",
        border: `1px dashed ${C.border2}`,
        borderRadius: 6,
        color: C.muted,
        fontSize: 12,
        padding: "5px 10px",
        cursor: "pointer",
        width: "100%",
        fontFamily: "inherit",
      }}
    >
      + Add keyword
    </button>
  </>
);

// ── Web crawl panel ───────────────────────────────────────────────────────────
const WebCrawlPanel = ({ onCrawlStart, C }) => {
  const [sharedKeywords, setSharedKeywords] = useState([""]);
  const [targets, setTargets] = useState([
    { url: "", extraKeywords: [], showExtra: false },
  ]);
  const [loading, setLoading] = useState(false);

  const addSharedKw = () => setSharedKeywords((k) => [...k, ""]);
  const setSharedKw = (i, v) =>
    setSharedKeywords((k) => k.map((x, j) => (j === i ? v : x)));
  const removeSharedKw = (i) =>
    setSharedKeywords((k) => k.filter((_, j) => j !== i));
  const addTarget = () =>
    setTargets((t) => [...t, { url: "", extraKeywords: [], showExtra: false }]);
  const removeTarget = (i) => setTargets((t) => t.filter((_, j) => j !== i));
  const setUrl = (i, v) =>
    setTargets((t) => t.map((x, j) => (j === i ? { ...x, url: v } : x)));
  const toggleExtra = (i) =>
    setTargets((t) =>
      t.map((x, j) =>
        j === i
          ? {
              ...x,
              showExtra: !x.showExtra,
              extraKeywords: x.extraKeywords.length ? x.extraKeywords : [""],
            }
          : x,
      ),
    );
  const addExtraKw = (i) =>
    setTargets((t) =>
      t.map((x, j) =>
        j === i ? { ...x, extraKeywords: [...x.extraKeywords, ""] } : x,
      ),
    );
  const setExtraKw = (i, ki, v) =>
    setTargets((t) =>
      t.map((x, j) =>
        j !== i
          ? x
          : {
              ...x,
              extraKeywords: x.extraKeywords.map((k, kj) =>
                kj === ki ? v : k,
              ),
            },
      ),
    );
  const removeExtraKw = (i, ki) =>
    setTargets((t) =>
      t.map((x, j) =>
        j !== i
          ? x
          : {
              ...x,
              extraKeywords: x.extraKeywords.filter((_, kj) => kj !== ki),
            },
      ),
    );

  const handleCrawl = async () => {
    const validTargets = targets.filter((t) => t.url.trim());
    const sharedClean = sharedKeywords.filter((k) => k.trim());
    if (!validTargets.length) {
      alert("Add at least one URL");
      return;
    }
    if (
      !sharedClean.length &&
      !validTargets.some((t) => t.extraKeywords.some((k) => k.trim()))
    ) {
      alert("Add at least one keyword");
      return;
    }
    setLoading(true);
    try {
      const r = await fetch(`${API}/crawl`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          shared_keywords: sharedClean,
          targets: validTargets.map((t) => ({
            url: t.url.trim(),
            extra_keywords: t.extraKeywords.filter((k) => k.trim()),
          })),
        }),
      });
      const d = await r.json();
      if (!r.ok) {
        alert(d.detail || "Failed");
        setLoading(false);
        return;
      }
      onCrawlStart?.(d.crawl_id);
    } catch (e) {
      alert("Failed: " + e.message);
    }
    setLoading(false);
  };

  return (
    <>
      <div
        style={{
          background: C.bg,
          border: `1px solid ${C.border2}`,
          borderRadius: 8,
          padding: "12px",
          marginBottom: 14,
        }}
      >
        <div
          style={{
            color: C.text,
            fontSize: 12,
            fontWeight: 600,
            marginBottom: 8,
          }}
        >
          Shared keywords{" "}
          <span style={{ color: C.muted, fontWeight: 400 }}>
            — checked on every URL
          </span>
        </div>
        <KeywordList
          keywords={sharedKeywords}
          onAdd={addSharedKw}
          onRemove={removeSharedKw}
          onChange={setSharedKw}
          C={C}
          placeholder="shared keyword"
        />
      </div>

      <div
        style={{
          color: C.muted,
          fontSize: 11,
          fontWeight: 600,
          textTransform: "uppercase",
          letterSpacing: ".6px",
          marginBottom: 10,
        }}
      >
        URLs to crawl
      </div>

      {targets.map((target, i) => (
        <div
          key={i}
          style={{
            background: C.bg,
            border: `1px solid ${C.border2}`,
            borderRadius: 8,
            padding: "12px",
            marginBottom: 10,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 8,
            }}
          >
            <span style={{ color: C.muted, fontSize: 11, fontWeight: 600 }}>
              URL {i + 1}
            </span>
            {targets.length > 1 && (
              <IconBtn
                onClick={() => removeTarget(i)}
                danger
                title="Remove URL"
                C={C}
              >
                ✕
              </IconBtn>
            )}
          </div>
          <Input
            placeholder="https://example.com"
            value={target.url}
            onChange={(v) => setUrl(i, v)}
            C={C}
            style={{ marginBottom: 8 }}
          />
          {!target.showExtra ? (
            <button
              onClick={() => toggleExtra(i)}
              style={{
                background: "none",
                border: "none",
                color: C.accent,
                fontSize: 11.5,
                cursor: "pointer",
                fontFamily: "inherit",
                padding: 0,
              }}
            >
              + add extra keywords for this URL only
            </button>
          ) : (
            <div style={{ marginTop: 6 }}>
              <div style={{ color: C.muted, fontSize: 11, marginBottom: 6 }}>
                Extra keywords (this URL only)
              </div>
              <KeywordList
                keywords={target.extraKeywords}
                onAdd={() => addExtraKw(i)}
                onRemove={(ki) => removeExtraKw(i, ki)}
                onChange={(ki, v) => setExtraKw(i, ki, v)}
                C={C}
                placeholder="extra keyword"
              />
            </div>
          )}
        </div>
      ))}

      <button
        onClick={addTarget}
        style={{
          background: "none",
          border: `1px dashed ${C.border2}`,
          borderRadius: 8,
          color: C.muted,
          fontSize: 13,
          padding: "10px",
          cursor: "pointer",
          width: "100%",
          fontFamily: "inherit",
          marginBottom: 16,
        }}
      >
        + Add another URL
      </button>
      <button
        onClick={handleCrawl}
        disabled={loading}
        style={{
          width: "100%",
          padding: "11px",
          borderRadius: 8,
          border: "none",
          background: loading ? C.border2 : C.accent,
          color: loading ? C.muted : "#fff",
          fontSize: 14,
          fontWeight: 600,
          cursor: loading ? "not-allowed" : "pointer",
          fontFamily: "inherit",
          letterSpacing: ".3px",
        }}
      >
        {loading ? "Starting…" : "▶  Run Web Crawl"}
      </button>
    </>
  );
};

// ── Folder scan panel ──────────────────────────────────────────────────────────
const FolderScanPanel = ({ onCrawlStart, C }) => {
  const [mode, setMode] = useState("upload");
  const [keywords, setKeywords] = useState([""]);
  const [folderPath, setFolderPath] = useState("");
  const [selectedFiles, setSelectedFiles] = useState([]);
  const [loading, setLoading] = useState(false);
  const fileInputRef = useRef(null);

  const addKw = () => setKeywords((k) => [...k, ""]);
  const setKw = (i, v) =>
    setKeywords((k) => k.map((x, j) => (j === i ? v : x)));
  const removeKw = (i) => setKeywords((k) => k.filter((_, j) => j !== i));
  const handleFolderSelect = (e) =>
    setSelectedFiles(Array.from(e.target.files || []));

  const handleUploadScan = async () => {
    const kwList = keywords.filter((k) => k.trim());
    if (!kwList.length) {
      alert("Add at least one keyword");
      return;
    }
    if (!selectedFiles.length) {
      alert("Choose a folder first");
      return;
    }
    setLoading(true);
    try {
      const formData = new FormData();
      selectedFiles.forEach((f) =>
        formData.append("files", f, f.webkitRelativePath || f.name),
      );
      formData.append("keywords", kwList.join(","));
      const r = await fetch(`${API}/scan-folder/upload`, {
        method: "POST",
        body: formData,
      });
      const d = await r.json();
      onCrawlStart?.(d.crawl_id);
    } catch (e) {
      alert("Upload failed: " + e.message);
    }
    setLoading(false);
  };

  const handlePathScan = async () => {
    const kwList = keywords.filter((k) => k.trim());
    if (!kwList.length) {
      alert("Add at least one keyword");
      return;
    }
    if (!folderPath.trim()) {
      alert("Enter a folder path");
      return;
    }
    setLoading(true);
    try {
      const r = await fetch(`${API}/scan-folder/path`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          folder_path: folderPath.trim(),
          keywords: kwList,
        }),
      });
      const d = await r.json();
      if (!r.ok) {
        alert(d.detail || "Scan failed");
        setLoading(false);
        return;
      }
      onCrawlStart?.(d.crawl_id);
    } catch (e) {
      alert("Scan failed: " + e.message);
    }
    setLoading(false);
  };

  return (
    <>
      <div style={{ display: "flex", gap: 6, marginBottom: 12 }}>
        <Pill
          active={mode === "upload"}
          onClick={() => setMode("upload")}
          C={C}
        >
          Upload folder
        </Pill>
        <Pill active={mode === "path"} onClick={() => setMode("path")} C={C}>
          Server path
        </Pill>
      </div>
      <div
        style={{
          background: C.bg,
          border: `1px solid ${C.border2}`,
          borderRadius: 8,
          padding: "12px",
          marginBottom: 12,
        }}
      >
        {mode === "upload" ? (
          <>
            <div style={{ color: C.muted, fontSize: 11, marginBottom: 8 }}>
              Select a folder — every PDF, Excel, CSV, and Word file inside it
              will be scanned.
            </div>
            <input
              ref={fileInputRef}
              type="file"
              webkitdirectory="true"
              directory=""
              multiple
              onChange={handleFolderSelect}
              style={{ display: "none" }}
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              style={{
                width: "100%",
                padding: "10px",
                borderRadius: 6,
                border: `1px dashed ${C.border2}`,
                background: "transparent",
                color: C.text,
                fontSize: 13,
                cursor: "pointer",
                fontFamily: "inherit",
                marginBottom: 8,
              }}
            >
              Choose folder…
            </button>
            {selectedFiles.length > 0 && (
              <div style={{ fontSize: 12, color: C.green, marginBottom: 4 }}>
                ✓ {selectedFiles.length} file
                {selectedFiles.length !== 1 ? "s" : ""} selected
              </div>
            )}
          </>
        ) : (
          <>
            <div style={{ color: C.muted, fontSize: 11, marginBottom: 8 }}>
              Path to a folder on the server running this API.
            </div>
            <Input
              placeholder="/data/regulatory_docs"
              value={folderPath}
              onChange={setFolderPath}
              C={C}
            />
          </>
        )}
        <div style={{ color: C.muted, fontSize: 11, margin: "12px 0 6px" }}>
          Keywords
        </div>
        <KeywordList
          keywords={keywords}
          onAdd={addKw}
          onRemove={removeKw}
          onChange={setKw}
          C={C}
        />
      </div>
      <button
        onClick={mode === "upload" ? handleUploadScan : handlePathScan}
        disabled={loading}
        style={{
          width: "100%",
          padding: "11px",
          borderRadius: 8,
          border: "none",
          background: loading ? C.border2 : C.amber,
          color: loading ? C.muted : "#fff",
          fontSize: 14,
          fontWeight: 600,
          cursor: loading ? "not-allowed" : "pointer",
          fontFamily: "inherit",
          letterSpacing: ".3px",
        }}
      >
        {loading ? "Scanning…" : "Scan Folder"}
      </button>
    </>
  );
};

// ── Sidebar ───────────────────────────────────────────────────────────────────
const Sidebar = ({ onCrawlStart, C, collapsed, onToggleCollapse }) => {
  const [sourceTab, setSourceTab] = useState("web");
  if (collapsed) return null;
  return (
    <aside
      style={{
        width: 340,
        minWidth: 340,
        background: C.surface,
        borderRight: `1px solid ${C.border}`,
        display: "flex",
        flexDirection: "column",
        height: "100%",
        overflow: "hidden",
        flexShrink: 0,
      }}
    >
      <div
        style={{
          padding: "18px 18px 14px",
          borderBottom: `1px solid ${C.border}`,
          display: "flex",
          alignItems: "center",
          gap: 10,
        }}
      >
        <div
          style={{
            width: 32,
            height: 32,
            borderRadius: 8,
            background: C.accent,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 16,
            color: "#fff",
          }}
        >
          ⚖
        </div>
        <div style={{ flex: 1 }}>
          <div
            style={{
              color: C.text,
              fontWeight: 700,
              fontSize: 14,
              lineHeight: 1,
            }}
          >
            RegIntel
          </div>
          <div style={{ color: C.muted, fontSize: 11, marginTop: 2 }}>
            Regulatory Intelligence
          </div>
        </div>
        <IconBtn onClick={onToggleCollapse} title="Hide sidebar" C={C}>
          ⟨⟨
        </IconBtn>
      </div>
      <div style={{ display: "flex", padding: "12px 16px 0", gap: 6 }}>
        <Pill
          active={sourceTab === "web"}
          onClick={() => setSourceTab("web")}
          C={C}
        >
          Web Crawl
        </Pill>
        <Pill
          active={sourceTab === "folder"}
          onClick={() => setSourceTab("folder")}
          C={C}
        >
          Folder Scan
        </Pill>
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: "16px" }}>
        {sourceTab === "web" ? (
          <WebCrawlPanel onCrawlStart={onCrawlStart} C={C} />
        ) : (
          <FolderScanPanel onCrawlStart={onCrawlStart} C={C} />
        )}
      </div>
    </aside>
  );
};

// ── Pagination ────────────────────────────────────────────────────────────────
const Pagination = ({ skip, limit, total, onChange, C }) => {
  const page = Math.floor(skip / limit) + 1;
  const pages = Math.ceil(total / limit);
  if (pages <= 1) return null;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 8,
        padding: "12px 16px",
        borderTop: `1px solid ${C.border}`,
        flexShrink: 0,
      }}
    >
      <span style={{ color: C.muted, fontSize: 12 }}>
        {skip + 1}–{Math.min(skip + limit, total)} of {total}
      </span>
      <div style={{ marginLeft: "auto", display: "flex", gap: 6 }}>
        <Pill
          active={false}
          onClick={() => onChange(Math.max(0, skip - limit))}
          C={C}
        >
          ← Prev
        </Pill>
        <span style={{ color: C.muted, fontSize: 13, alignSelf: "center" }}>
          {page} / {pages}
        </span>
        <Pill
          active={false}
          onClick={() => onChange(Math.min((pages - 1) * limit, skip + limit))}
          C={C}
        >
          Next →
        </Pill>
      </div>
    </div>
  );
};

// ── Selection Toolbar ─────────────────────────────────────────────────────────
const SelectionToolbar = ({
  C,
  count,
  onClear,
  onKeepSelected,
  onDeleteSelected,
  busy,
}) => {
  if (count === 0) return null;
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 12,
        background: C.accentLo,
        border: `1px solid ${C.accent}50`,
        borderRadius: 8,
        padding: "10px 16px",
        margin: "0 24px 12px",
        flexShrink: 0,
        flexWrap: "wrap",
      }}
    >
      <span style={{ color: C.accent, fontSize: 13, fontWeight: 600 }}>
        {count} row{count !== 1 ? "s" : ""} selected
      </span>
      <span style={{ color: C.muted, fontSize: 12 }}>
        Selection persists across pages and filters until acted on
      </span>
      <div style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
        <button
          onClick={onClear}
          style={{
            background: "transparent",
            border: `1px solid ${C.border2}`,
            borderRadius: 6,
            color: C.muted,
            padding: "6px 14px",
            fontSize: 12.5,
            cursor: "pointer",
            fontFamily: "inherit",
          }}
        >
          Clear selection
        </button>
        <button
          onClick={onKeepSelected}
          disabled={busy}
          style={{
            background: C.green,
            border: "none",
            borderRadius: 6,
            color: "#fff",
            padding: "6px 14px",
            fontSize: 12.5,
            cursor: busy ? "not-allowed" : "pointer",
            fontFamily: "inherit",
            fontWeight: 600,
            opacity: busy ? 0.6 : 1,
          }}
          title="Deletes everything matching the current filter EXCEPT the selected rows"
        >
          Keep selected — delete rest in view
        </button>
        <button
          onClick={onDeleteSelected}
          disabled={busy}
          style={{
            background: C.red,
            border: "none",
            borderRadius: 6,
            color: "#fff",
            padding: "6px 14px",
            fontSize: 12.5,
            cursor: busy ? "not-allowed" : "pointer",
            fontFamily: "inherit",
            fontWeight: 600,
            opacity: busy ? 0.6 : 1,
          }}
        >
          Delete selected
        </button>
      </div>
    </div>
  );
};
function Dashboard({ user, setUser }) {
  const [themeMode, setThemeMode] = useState("dark");
  const C = THEMES[themeMode];

  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [tab, setTab] = useState("html");
  const [crawlId, setCrawlId] = useState(null);

  const [htmlData, setHtmlData] = useState([]);
  const [fileData, setFileData] = useState([]);
  const [htmlTotal, setHtmlTotal] = useState(0);
  const [fileTotal, setFileTotal] = useState(0);
  const [htmlSkip, setHtmlSkip] = useState(0);
  const [fileSkip, setFileSkip] = useState(0);

  const [filterKw, setFilterKw] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [filterOrigin, setFilterOrigin] = useState("");
  const [filterSourceUrl, setFilterSourceUrl] = useState("");
  const [loading, setLoading] = useState(false);
  const logout = () => {
    localStorage.removeItem("user");
    setUser(null);
  };

  const [selectedHtmlIds, setSelectedHtmlIds] = useState(new Set());
  const [selectedFileIds, setSelectedFileIds] = useState(new Set());
  const [actionBusy, setActionBusy] = useState(false);

  const selectedIds = tab === "html" ? selectedHtmlIds : selectedFileIds;
  const setSelectedIds =
    tab === "html" ? setSelectedHtmlIds : setSelectedFileIds;
  const LIMIT = 100;

  const fetchHtml = useCallback(
    async (skip = 0) => {
      setLoading(true);
      try {
        const p = new URLSearchParams({ limit: LIMIT, skip });
        if (filterKw) p.set("keyword", filterKw);
        if (dateFrom) p.set("date_from", dateFrom);
        if (dateTo) p.set("date_to", dateTo);
        if (filterSourceUrl) p.set("source_url", filterSourceUrl);
        const r = await fetch(`${API}/findings?${p}`);
        const d = await r.json();
        setHtmlData(d.results ?? []);
        setHtmlTotal(d.total ?? 0);
        setHtmlSkip(skip);
      } catch {}
      setLoading(false);
    },
    [filterKw, dateFrom, dateTo, filterSourceUrl],
  );

  const fetchFiles = useCallback(
    async (skip = 0) => {
      setLoading(true);
      try {
        const p = new URLSearchParams({ limit: LIMIT, skip });
        if (filterKw) p.set("keyword", filterKw);
        if (dateFrom) p.set("date_from", dateFrom);
        if (dateTo) p.set("date_to", dateTo);
        if (filterOrigin) p.set("origin", filterOrigin);
        if (filterSourceUrl) p.set("source_url", filterSourceUrl);
        const r = await fetch(`${API}/file-findings?${p}`);
        const d = await r.json();
        setFileData(d.results ?? []);
        setFileTotal(d.total ?? 0);
        setFileSkip(skip);
      } catch {}
      setLoading(false);
    },
    [filterKw, dateFrom, dateTo, filterOrigin, filterSourceUrl],
  );

  useEffect(() => {
    fetchHtml(0);
  }, [fetchHtml]);
  useEffect(() => {
    fetchFiles(0);
  }, [fetchFiles]);

  const handleCrawlDone = () => {
    fetchHtml(0);
    fetchFiles(0);
  };

  const toggleOne = (id) =>
    setSelectedIds((prev) => {
      const n = new Set(prev);
      n.has(id) ? n.delete(id) : n.add(id);
      return n;
    });
  const toggleAll = (rows) =>
    setSelectedIds((prev) => {
      const allCk = rows.every((r) => prev.has(r._id));
      const n = new Set(prev);
      rows.forEach((r) => (allCk ? n.delete(r._id) : n.add(r._id)));
      return n;
    });
  const clearSelection = () => setSelectedIds(new Set());

  const handleDeleteSelected = async () => {
    if (!selectedIds.size) return;
    if (
      !window.confirm(`Permanently delete ${selectedIds.size} selected row(s)?`)
    )
      return;
    setActionBusy(true);
    try {
      await fetch(`${API}/findings/bulk-delete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          collection: tab === "html" ? "findings" : "file_findings",
          ids: Array.from(selectedIds),
        }),
      });
      clearSelection();
      tab === "html" ? fetchHtml(htmlSkip) : fetchFiles(fileSkip);
    } catch (e) {
      alert("Delete failed: " + e.message);
    }
    setActionBusy(false);
  };

  const handleKeepSelected = async () => {
    if (!selectedIds.size) return;
    const total = tab === "html" ? htmlTotal : fileTotal;
    const toDelete = total - selectedIds.size;
    if (toDelete <= 0) {
      alert("Nothing to delete — all matching rows are already selected.");
      return;
    }
    if (
      !window.confirm(
        `This will delete ${toDelete} row(s) matching your filter but NOT selected. The ${selectedIds.size} selected row(s) will be kept. Continue?`,
      )
    )
      return;
    setActionBusy(true);

    try {
      await fetch(`${API}/findings/bulk-keep`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          collection: tab === "html" ? "findings" : "file_findings",
          ids: Array.from(selectedIds),
          scope: {
            keyword: filterKw || null,
            date_from: dateFrom || null,
            date_to: dateTo || null,
            origin: tab === "files" ? filterOrigin || null : null,
            source_url: filterSourceUrl || null,
          },
        }),
      });
      clearSelection();
      tab === "html" ? fetchHtml(0) : fetchFiles(0);
    } catch (e) {
      alert("Action failed: " + e.message);
    }
    setActionBusy(false);
  };

  return (
    <div
      style={{
        display: "flex",
        height: "100vh",
        width: "100vw",
        background: C.bg,
        color: C.text,
        fontFamily: "'Inter', system-ui, sans-serif",
        fontSize: 14,
        overflow: "hidden",
        boxSizing: "border-box",
      }}
    >
      <style>{`
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
        * { box-sizing: border-box; margin: 0; padding: 0; }
        html, body, #root { height: 100%; width: 100%; }
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-track { background: transparent; }
        ::-webkit-scrollbar-thumb { background: ${C.border2}; border-radius: 3px; }
        input::placeholder { color: ${C.faint}; }
        @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.4} }
        tr:hover td { filter: brightness(1.05); }
      `}</style>

      <Sidebar
        onCrawlStart={(id) => setCrawlId(id)}
        C={C}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed(true)}
      />

      <main
        style={{
          flex: 1,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          minWidth: 0,
        }}
      >
        {/* header */}
        <div
          style={{
            padding: "14px 24px",
            borderBottom: `1px solid ${C.border}`,
            display: "flex",
            alignItems: "center",
            gap: 12,
            flexShrink: 0,
            flexWrap: "wrap",
          }}
        >
          {sidebarCollapsed && (
            <IconBtn
              onClick={() => setSidebarCollapsed(false)}
              title="Show sidebar"
              C={C}
            >
              ⟩⟩
            </IconBtn>
          )}
          <h1
            style={{
              fontSize: 17,
              fontWeight: 700,
              color: C.text,
              whiteSpace: "nowrap",
            }}
          >
            Regulatory Intelligence
            <span style={{ color: C.accent }}> Dashboard</span>
          </h1>

          <div
            style={{
              marginLeft: "auto",
              display: "flex",
              gap: 8,
              alignItems: "center",
              flexWrap: "wrap",
            }}
          >
            <Input
              placeholder="Filter keyword…"
              value={filterKw}
              onChange={setFilterKw}
              C={C}
              style={{ width: 140 }}
            />
            <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <span style={{ color: C.muted, fontSize: 11 }}>From</span>
              <Input
                type="date"
                value={dateFrom}
                onChange={setDateFrom}
                C={C}
                style={{ width: 130 }}
              />
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <span style={{ color: C.muted, fontSize: 11 }}>To</span>
              <Input
                type="date"
                value={dateTo}
                onChange={setDateTo}
                C={C}
                style={{ width: 130 }}
              />
            </div>
            {tab === "files" && (
              <select
                value={filterOrigin}
                onChange={(e) => setFilterOrigin(e.target.value)}
                style={{
                  background: C.bg,
                  border: `1px solid ${C.border2}`,
                  borderRadius: 6,
                  color: C.text,
                  padding: "7px 10px",
                  fontSize: 13,
                  fontFamily: "inherit",
                }}
              >
                <option value="">All sources</option>
                <option value="web">Web only</option>
                <option value="folder">Folder only</option>
              </select>
            )}
            <button
              onClick={() => {
                fetchHtml(0);
                fetchFiles(0);
              }}
              style={{
                background: C.accentMd,
                border: `1px solid ${C.accent}`,
                borderRadius: 6,
                color: C.accent,
                padding: "7px 14px",
                fontSize: 13,
                cursor: "pointer",
                fontFamily: "inherit",
                fontWeight: 500,
              }}
            >
              Apply
            </button>
            <IconBtn
              onClick={() =>
                setThemeMode((m) => (m === "dark" ? "light" : "dark"))
              }
              title="Toggle theme"
              C={C}
            >
              {themeMode === "dark" ? "☀" : "☾"}
            </IconBtn>
          </div>
        </div>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            marginLeft: 20,
          }}
        >
          <img
            src={user.picture}
            alt={user.name}
            style={{
              width: 40,
              height: 40,
              borderRadius: "50%",
              objectFit: "cover",
              border: `2px solid ${C.accent}`,
            }}
          />

          <div>
            <div style={{ fontWeight: 600 }}>{user.name}</div>

            <div
              style={{
                fontSize: 11,
                color: C.muted,
              }}
            >
              {user.email}
            </div>
          </div>

          <button
            onClick={logout}
            style={{
              marginLeft: 10,
              padding: "7px 12px",
              borderRadius: 6,
              border: "none",
              background: "#ef4444",
              color: "white",
              cursor: "pointer",
            }}
          >
            Logout
          </button>
        </div>

        <div style={{ padding: "12px 24px 0", flexShrink: 0 }}>
          {crawlId && (
            <CrawlStrip
              crawlId={crawlId}
              onDone={handleCrawlDone}
              C={C}
              onFilterUrl={(url) => setFilterSourceUrl(url)}
            />
          )}
          {filterSourceUrl && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                background: C.accentLo,
                border: `1px solid ${C.accent}40`,
                borderRadius: 8,
                padding: "8px 14px",
                marginBottom: 12,
              }}
            >
              <span style={{ color: C.accent, fontSize: 12, fontWeight: 600 }}>
                Filtered to URL:
              </span>
              <span
                style={{
                  color: C.text,
                  fontSize: 12,
                  fontFamily: "monospace",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                  maxWidth: 400,
                }}
              >
                {filterSourceUrl}
              </span>
              <button
                onClick={() => setFilterSourceUrl("")}
                style={{
                  background: "none",
                  border: "none",
                  color: C.muted,
                  cursor: "pointer",
                  fontSize: 12,
                  marginLeft: "auto",
                  fontFamily: "inherit",
                }}
              >
                ✕ clear
              </button>
            </div>
          )}
        </div>

        {/* stats */}
        <div
          style={{
            display: "flex",
            gap: 12,
            padding: "0 24px 12px",
            flexShrink: 0,
            flexWrap: "wrap",
          }}
        >
          {[
            { label: "HTML & Table Findings", value: htmlTotal, color: C.blue },
            { label: "File Findings", value: fileTotal, color: C.accent },
            {
              label: "Total Findings",
              value: htmlTotal + fileTotal,
              color: C.green,
            },
          ].map((s) => (
            <div
              key={s.label}
              style={{
                flex: "1 1 180px",
                background: C.surface,
                border: `1px solid ${C.border}`,
                borderRadius: 8,
                padding: "12px 16px",
                boxShadow: C.shadow,
              }}
            >
              <div
                style={{
                  color: C.muted,
                  fontSize: 11,
                  fontWeight: 600,
                  textTransform: "uppercase",
                  letterSpacing: ".5px",
                }}
              >
                {s.label}
              </div>
              <div
                style={{
                  color: s.color,
                  fontSize: 26,
                  fontWeight: 700,
                  fontFamily: "monospace",
                  marginTop: 4,
                }}
              >
                {s.value.toLocaleString()}
              </div>
            </div>
          ))}
        </div>

        {/* tab bar */}
        <div
          style={{
            display: "flex",
            gap: 8,
            padding: "0 24px 12px",
            flexShrink: 0,
            alignItems: "center",
            flexWrap: "wrap",
          }}
        >
          <Pill active={tab === "html"} onClick={() => setTab("html")} C={C}>
            HTML &amp; Tables
            <span
              style={{
                fontFamily: "monospace",
                fontSize: 11,
                color: tab === "html" ? C.accent : C.muted,
              }}
            >
              {htmlTotal}
            </span>
          </Pill>
          <Pill active={tab === "files"} onClick={() => setTab("files")} C={C}>
            Files (PDF / Excel / Word)
            <span
              style={{
                fontFamily: "monospace",
                fontSize: 11,
                color: tab === "files" ? C.accent : C.muted,
              }}
            >
              {fileTotal}
            </span>
          </Pill>
          {(selectedHtmlIds.size > 0 || selectedFileIds.size > 0) && (
            <span style={{ color: C.muted, fontSize: 11, marginLeft: 4 }}>
              {selectedHtmlIds.size > 0 &&
                `${selectedHtmlIds.size} selected in HTML`}
              {selectedHtmlIds.size > 0 && selectedFileIds.size > 0 && " · "}
              {selectedFileIds.size > 0 &&
                `${selectedFileIds.size} selected in Files`}
            </span>
          )}
          {loading && (
            <span style={{ color: C.muted, fontSize: 12, marginLeft: "auto" }}>
              Loading…
            </span>
          )}
        </div>

        <SelectionToolbar
          C={C}
          count={selectedIds.size}
          busy={actionBusy}
          onClear={clearSelection}
          onKeepSelected={handleKeepSelected}
          onDeleteSelected={handleDeleteSelected}
        />

        {/* table */}
        <div
          style={{
            flex: 1,
            overflow: "hidden",
            display: "flex",
            flexDirection: "column",
            margin: "0 24px 24px",
            background: C.surface,
            border: `1px solid ${C.border}`,
            borderRadius: 8,
            boxShadow: C.shadow,
          }}
        >
          <div style={{ flex: 1, overflowY: "auto" }}>
            {tab === "html" && (
              <HtmlTable
                rows={htmlData}
                C={C}
                selected={selectedIds}
                onToggle={toggleOne}
                onToggleAll={toggleAll}
              />
            )}
            {tab === "files" && (
              <FileTable
                rows={fileData}
                C={C}
                selected={selectedIds}
                onToggle={toggleOne}
                onToggleAll={toggleAll}
              />
            )}
          </div>
          {tab === "html" && (
            <Pagination
              skip={htmlSkip}
              limit={LIMIT}
              total={htmlTotal}
              onChange={fetchHtml}
              C={C}
            />
          )}
          {tab === "files" && (
            <Pagination
              skip={fileSkip}
              limit={LIMIT}
              total={fileTotal}
              onChange={fetchFiles}
              C={C}
            />
          )}
        </div>
      </main>
    </div>
  );
}
export default Dashboard;
