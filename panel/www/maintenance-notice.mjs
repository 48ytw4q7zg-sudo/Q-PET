// A report can trigger one short desktop bubble per session. Do not interrupt
// chat/media, present an old failed attempt as new, or display upstream text.
export function maintenanceBubble(review, previousId, bubbleBusy) {
  const report = review?.report;
  if (bubbleBusy || review?.attemptStatus !== 'completed' || review?.unread !== true ||
      report?.potentialImpact !== true || !/^[a-f0-9]{32}$/.test(report.id || '') || report.id === previousId) return null;
  return { id: report.id, text: '上游检查发现可能影响 Q-PET 的变更，点击更新提醒查看摘要、风险和验证项。' };
}
