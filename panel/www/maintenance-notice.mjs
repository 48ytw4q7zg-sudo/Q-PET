// The backend owns durable delivery claims. The unread badge remains until
// acknowledgement, even if the page exits after claiming a short bubble.
export function maintenanceBubble(review, previousId, bubbleBusy) {
  const report = review?.report;
  if (bubbleBusy || review?.attemptStatus !== 'completed' || review?.unread !== true || review?.noticePending !== true ||
      report?.potentialImpact !== true || !/^[a-f0-9]{32}$/.test(report.id || '') || report.id === previousId) return null;
  return { id: report.id, text: '上游检查发现可能影响 Q-PET 的变更，点击更新提醒查看摘要、风险和验证项。' };
}

export async function claimMaintenanceBubble(review, previousId, bubbleBusy, claim) {
  const notice = maintenanceBubble(review, previousId, bubbleBusy);
  if (!notice) return null;
  const result = await claim(notice.id);
  // A false pending flag can mean another window won. Only this request's
  // explicit, durably saved claim authorizes displaying the bubble.
  return result?.claimed === true && result.review?.report?.id === notice.id && result.review?.unread === true ? notice : null;
}
