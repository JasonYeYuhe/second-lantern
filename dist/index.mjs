import { jsxs as a, Fragment as v, jsx as t } from "react/jsx-runtime";
import { useAppApi as F, useAppInfo as B } from "@kirocrew/app-sdk";
import { PageHeader as L, StatCard as k, Btn as x, Card as j } from "@kirocrew/app-sdk/ui";
import { useState as y, useCallback as N, useEffect as M, useMemo as _ } from "react";
const b = "/api/apps/second-lantern", z = {
  true: "True",
  false: "False",
  stale: "Stale",
  unchecked: "Not checked yet"
}, R = {
  true: "rgba(34,197,94,0.20)",
  false: "rgba(239,68,68,0.22)",
  stale: "rgba(234,179,8,0.22)",
  unchecked: "rgba(148,163,184,0.22)"
}, O = {
  url: "URL answers",
  git_sync: "local main = remote main, tree clean",
  gh_checks: "GitHub checks passed",
  file: "file contains text"
};
function I(e) {
  return e === null ? "never" : e < 60 ? `${e}s ago` : e < 3600 ? `${Math.floor(e / 60)} min ago` : e < 86400 ? `${Math.floor(e / 3600)} h ago` : `${Math.floor(e / 86400)} d ago`;
}
function W(e) {
  const n = e.spec;
  return e.type === "url" ? `${n.method ?? "GET"} ${String(n.url)}` : e.type === "git_sync" ? `${String(n.path)} (${String(n.remote)}/${String(n.branch)})` : e.type === "gh_checks" ? `${String(n.repo)} @ ${String(n.branch)}` : String(n.path);
}
function P(e) {
  return Object.entries(e.facts).map(([n, i]) => `${n}: ${String(i)}`).join("  ·  ");
}
const C = {
  background: "transparent",
  color: "inherit",
  border: "1px solid rgba(148,163,184,0.45)",
  borderRadius: 6,
  padding: "6px 8px",
  fontSize: 13,
  width: "100%"
};
function H({ status: e }) {
  return /* @__PURE__ */ t(
    "span",
    {
      style: {
        background: R[e],
        borderRadius: 999,
        padding: "2px 10px",
        fontSize: 12,
        fontWeight: 600,
        whiteSpace: "nowrap"
      },
      children: z[e]
    }
  );
}
function w({ r: e, title: n }) {
  return /* @__PURE__ */ a("div", { style: { marginTop: 8 }, children: [
    /* @__PURE__ */ a("div", { className: "text-xs text-muted", children: [
      n,
      " · ",
      new Date(e.checkedAt * 1e3).toLocaleString(),
      " · ",
      e.durationMs,
      " ms"
    ] }),
    /* @__PURE__ */ t("div", { style: { fontSize: 13 }, children: e.summary }),
    Object.keys(e.facts).length > 0 && /* @__PURE__ */ t("div", { className: "text-xs text-muted", style: { fontFamily: "monospace" }, children: P(e) }),
    e.snippet && /* @__PURE__ */ t(
      "pre",
      {
        style: {
          margin: "6px 0 0",
          padding: 8,
          background: "rgba(148,163,184,0.12)",
          borderRadius: 6,
          fontSize: 12,
          whiteSpace: "pre-wrap",
          wordBreak: "break-all",
          maxHeight: 96,
          overflow: "hidden"
        },
        children: e.snippet
      }
    )
  ] });
}
function U({ c: e, onCheck: n, onRemove: i, busy: o }) {
  const [c, p] = y(e.status === "false");
  return /* @__PURE__ */ a(j, { children: [
    /* @__PURE__ */ a("div", { style: { display: "flex", gap: 12, alignItems: "flex-start", justifyContent: "space-between" }, children: [
      /* @__PURE__ */ a("div", { style: { minWidth: 0 }, children: [
        /* @__PURE__ */ t("div", { style: { fontWeight: 600 }, children: e.text }),
        /* @__PURE__ */ a("div", { className: "text-xs text-muted", style: { wordBreak: "break-all" }, children: [
          O[e.type],
          " · ",
          W(e)
        ] })
      ] }),
      /* @__PURE__ */ t(H, { status: e.status })
    ] }),
    /* @__PURE__ */ a("div", { className: "text-xs text-muted", style: { marginTop: 6 }, children: [
      "Last checked ",
      I(e.ageSeconds),
      " · every ",
      Math.round(e.interval / 60),
      " min",
      e.status === "stale" && " · this result is too old to count"
    ] }),
    e.last && /* @__PURE__ */ t("div", { style: { fontSize: 13, marginTop: 4 }, children: e.last.summary }),
    c && e.last && /* @__PURE__ */ t(w, { r: e.last, title: "Latest evidence" }),
    c && e.lastOk && e.last && e.lastOk.checkedAt !== e.last.checkedAt && /* @__PURE__ */ t(w, { r: e.lastOk, title: "Last time it was true" }),
    c && e.lastFail && e.last && e.lastFail.checkedAt !== e.last.checkedAt && /* @__PURE__ */ t(w, { r: e.lastFail, title: "Last time it was false" }),
    /* @__PURE__ */ a("div", { style: { display: "flex", gap: 8, marginTop: 10 }, children: [
      /* @__PURE__ */ t(x, { onClick: () => n(e.id), disabled: o, children: "Check now" }),
      e.last && /* @__PURE__ */ t(x, { onClick: () => p(!c), children: c ? "Hide evidence" : "Show evidence" }),
      /* @__PURE__ */ t(x, { onClick: () => i(e.id), disabled: o, children: "Remove" })
    ] })
  ] });
}
const $ = {
  project: "",
  text: "",
  type: "url",
  interval: 300,
  url: "",
  expectStatus: 200,
  expectContentType: "",
  jsonField: "",
  bodyContains: "",
  path: "",
  branch: "main",
  repo: "",
  contains: "",
  notContains: ""
};
function G(e) {
  let n = {};
  return e.type === "url" ? (n = { url: e.url, expectStatus: Number(e.expectStatus) }, e.expectContentType && (n.expectContentType = e.expectContentType), e.jsonField && (n.jsonField = e.jsonField, n.expectJson = !0), e.bodyContains && (n.bodyContains = e.bodyContains)) : e.type === "git_sync" ? n = { path: e.path, branch: e.branch || "main" } : e.type === "gh_checks" ? n = { repo: e.repo, branch: e.branch || "main" } : (n = { path: e.path }, e.contains && (n.contains = e.contains), e.notContains && (n.notContains = e.notContains)), { project: e.project, text: e.text, type: e.type, interval: Number(e.interval), spec: n };
}
function D({ projects: e, onAdd: n, busy: i }) {
  const [o, c] = y($), [p, f] = y(null), h = (d) => (g) => c({ ...o, [d]: g.target.value }), u = async () => {
    const d = await n(G(o));
    f(d), d || c({ ...$, project: o.project, type: o.type });
  }, l = (d, g, S = "") => /* @__PURE__ */ a("label", { style: { display: "block", fontSize: 12 }, children: [
    d,
    /* @__PURE__ */ t("input", { style: C, value: String(o[g]), placeholder: S, onChange: h(g) })
  ] });
  return /* @__PURE__ */ a(j, { children: [
    /* @__PURE__ */ t("div", { style: { fontWeight: 600, marginBottom: 8 }, children: "Add a claim" }),
    /* @__PURE__ */ a("div", { style: { display: "grid", gap: 8, gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))" }, children: [
      /* @__PURE__ */ a("label", { style: { display: "block", fontSize: 12 }, children: [
        "Project",
        /* @__PURE__ */ t("input", { style: C, list: "sl-projects", value: o.project, onChange: h("project"), placeholder: "onibi" }),
        /* @__PURE__ */ t("datalist", { id: "sl-projects", children: e.map((d) => /* @__PURE__ */ t("option", { value: d }, d)) })
      ] }),
      l("Claim (a sentence)", "text", "The board API is live"),
      /* @__PURE__ */ a("label", { style: { display: "block", fontSize: 12 }, children: [
        "Check",
        /* @__PURE__ */ a("select", { style: C, value: o.type, onChange: h("type"), children: [
          /* @__PURE__ */ t("option", { value: "url", children: "URL answers" }),
          /* @__PURE__ */ t("option", { value: "git_sync", children: "local main equals remote main" }),
          /* @__PURE__ */ t("option", { value: "gh_checks", children: "GitHub checks passed" }),
          /* @__PURE__ */ t("option", { value: "file", children: "file contains text" })
        ] })
      ] }),
      l("Every (seconds, 60 or more)", "interval"),
      o.type === "url" && /* @__PURE__ */ a(v, { children: [
        l("URL", "url", "https://example.com/api/board"),
        l("Expected status", "expectStatus"),
        l("Content type contains (optional)", "expectContentType", "json"),
        l("JSON field must exist (optional)", "jsonField", "items.0.id"),
        l("Body contains (optional)", "bodyContains")
      ] }),
      o.type === "git_sync" && /* @__PURE__ */ a(v, { children: [
        l("Folder (absolute path)", "path", "/Users/me/project"),
        l("Branch", "branch")
      ] }),
      o.type === "gh_checks" && /* @__PURE__ */ a(v, { children: [
        l("Repository", "repo", "owner/name"),
        l("Branch", "branch")
      ] }),
      o.type === "file" && /* @__PURE__ */ a(v, { children: [
        l("File (absolute path)", "path", "/Users/me/project/README.md"),
        l("Must contain (optional)", "contains"),
        l("Must not contain (optional)", "notContains")
      ] })
    ] }),
    p && /* @__PURE__ */ t("div", { style: { marginTop: 8, fontSize: 13, color: "rgb(239,68,68)" }, children: p }),
    /* @__PURE__ */ t("div", { style: { marginTop: 10 }, children: /* @__PURE__ */ t(x, { onClick: u, disabled: i, children: "Add claim" }) })
  ] });
}
function Q() {
  const e = F(), n = B(), [i, o] = y(null), [c, p] = y(null), [f, h] = y(!1), u = N(async () => {
    try {
      o(await e.get(`${b}/state`)), p(null);
    } catch (r) {
      p(r instanceof Error ? r.message : String(r));
    }
  }, [e]);
  M(() => {
    if (n.active === !1) return;
    u();
    const r = setInterval(() => void u(), 1e4);
    return () => clearInterval(r);
  }, [u, n.active]);
  const l = async (r) => {
    h(!0);
    try {
      await r(), await u();
    } catch (s) {
      p(s instanceof Error ? s.message : String(s));
    } finally {
      h(!1);
    }
  }, d = () => l(() => e.post(`${b}/check`, {})), g = (r) => l(() => e.post(`${b}/check`, { id: r })), S = (r) => l(() => e.del(`${b}/claims/${r}`)), E = async (r) => {
    h(!0);
    try {
      return await e.post(`${b}/claims`, r), await u(), null;
    } catch (s) {
      const m = s instanceof Error ? s.message : String(s), A = m.match(/"error"\s*:\s*"([^"]*)"/);
      return A ? A[1] : m;
    } finally {
      h(!1);
    }
  }, T = _(() => {
    const r = /* @__PURE__ */ new Map();
    for (const s of (i == null ? void 0 : i.claims) ?? []) r.set(s.project, [...r.get(s.project) ?? [], s]);
    return [...r.entries()].sort(([s], [m]) => s.localeCompare(m));
  }, [i]);
  return /* @__PURE__ */ a(v, { children: [
    /* @__PURE__ */ t(
      L,
      {
        title: "Second Lantern",
        subtitle: "When an agent says it's live, a second lantern goes and looks."
      }
    ),
    /* @__PURE__ */ a("div", { className: "px-6 pb-8 overflow-y-auto flex-1 min-h-0", children: [
      /* @__PURE__ */ a("div", { className: "grid gap-3.5 grid-cols-[repeat(auto-fit,minmax(150px,1fr))] mb-4", children: [
        /* @__PURE__ */ t(k, { label: "True", value: String((i == null ? void 0 : i.counts.true) ?? 0) }),
        /* @__PURE__ */ t(k, { label: "False", value: String((i == null ? void 0 : i.counts.false) ?? 0), accent: ((i == null ? void 0 : i.counts.false) ?? 0) > 0 }),
        /* @__PURE__ */ t(k, { label: "Stale", value: String((i == null ? void 0 : i.counts.stale) ?? 0) }),
        /* @__PURE__ */ t(k, { label: "Not checked yet", value: String((i == null ? void 0 : i.counts.unchecked) ?? 0) })
      ] }),
      /* @__PURE__ */ t("div", { style: { display: "flex", gap: 8, marginBottom: 12 }, children: /* @__PURE__ */ t(x, { onClick: d, disabled: f || !(i != null && i.claims.length), children: "Check all now" }) }),
      c && /* @__PURE__ */ t("div", { style: { marginBottom: 12, fontSize: 13, color: "rgb(239,68,68)" }, children: c }),
      i && i.claims.length === 0 && /* @__PURE__ */ a(j, { children: [
        /* @__PURE__ */ t("div", { style: { fontWeight: 600 }, children: "No claims yet" }),
        /* @__PURE__ */ t("p", { className: "text-sm text-muted", children: 'Add a claim below: a sentence such as "The API is live" and a check that can prove it.' })
      ] }),
      T.map(([r, s]) => /* @__PURE__ */ a("div", { style: { marginBottom: 16 }, children: [
        /* @__PURE__ */ t("div", { style: { fontWeight: 700, margin: "8px 0" }, children: r }),
        /* @__PURE__ */ t("div", { style: { display: "grid", gap: 10 }, children: s.map((m) => /* @__PURE__ */ t(U, { c: m, onCheck: g, onRemove: S, busy: f }, m.id)) })
      ] }, r)),
      /* @__PURE__ */ t(D, { projects: T.map(([r]) => r), onAdd: E, busy: f })
    ] })
  ] });
}
export {
  Q as default
};
