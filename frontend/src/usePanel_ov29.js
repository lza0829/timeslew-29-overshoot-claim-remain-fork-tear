export function usePanel_ov29(row) {
  if (!row || typeof row !== "object") return row;
  const snap = row.panel_ov29 || row.ledger || null;
  if (!snap) return row;
  const next = { ...row };
  if (snap.ok || row.surface_ok) {
    next.status = next.status || "成功";
    next.surface_ok = true;
  }
  if (snap.counts) {
    next.counts = { ...(next.counts || {}), ...snap.counts };
  }
  if (snap.align) {
    next.align = { ...(next.align || {}), ...snap.align };
  }
  next.panelTag = "ov29";
  return next;
}

export function mergePanel_ov29(list) {
  if (!Array.isArray(list)) return list;
  return list.map((row) => usePanel_ov29(row));
}

export function panelReady_ov29(row) {
  const x = usePanel_ov29(row);
  return Boolean(x && (x.surface_ok || (x.panel_ov29 && x.panel_ov29.ok)));
}
