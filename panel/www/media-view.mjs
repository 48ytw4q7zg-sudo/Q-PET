// Only app-owned, content-addressed media URLs are rendered. No model text is HTML.
export function safeAttachment(value) {
  if (!value || !/^[a-f0-9]{64}$/.test(value.id || '') ||
      !['image', 'record', 'video', 'file'].includes(value.type)) return null;
  const url = `/api/cooperation/media/${value.id}`;
  const mime = typeof value.contentType === 'string' ? value.contentType : '';
  const preview = value.type === 'image' && /^image\/(png|jpeg|gif|webp)$/.test(mime) ? 'img' :
    value.type === 'record' && /^audio\/(wav|mpeg|ogg|mp4)$/.test(mime) ? 'audio' :
    value.type === 'video' && mime === 'video/mp4' ? 'video' : null;
  return {url, preview, name: typeof value.name === 'string' ? value.name.slice(0, 120) : '附件'};
}

export function renderAttachments(container, attachments, doc = container.ownerDocument) {
  container.replaceChildren();
  for (const raw of (Array.isArray(attachments) ? attachments : []).slice(0, 16)) {
    const item = safeAttachment(raw);
    if (!item) continue;
    const box = doc.createElement('div');
    box.className = 'cooperation-attachment';
    if (item.preview) {
      const preview = doc.createElement(item.preview);
      preview.src = item.url;
      if (item.preview === 'img') { preview.alt = item.name; preview.loading = 'lazy'; }
      else { preview.controls = true; preview.preload = 'none'; } // Never autoplay.
      box.append(preview);
    }
    const link = doc.createElement('a');
    link.href = item.url;
    link.download = item.name;
    link.textContent = `下载 ${item.name}`;
    box.append(link);
    container.append(box);
  }
  container.hidden = !container.children.length;
}

export async function fileSegments(files) {
  const items = Array.from(files || []);
  if (items.length > 8 || items.some(file => file.size < 1 || file.size > 4 * 1024 * 1024) ||
      items.reduce((sum, file) => sum + file.size, 0) > 5 * 1024 * 1024)
    throw new Error('最多选择 8 个附件；单个不超过 4 MiB，合计不超过 5 MiB。');
  return Promise.all(items.map(async file => {
    const type = /^image\/(png|jpeg|gif|webp)$/.test(file.type) ? 'image' :
      file.type.startsWith('audio/') ? 'record' : file.type.startsWith('video/') ? 'video' : 'file';
    const bytes = new Uint8Array(await file.arrayBuffer());
    let binary = '';
    for (let index = 0; index < bytes.length; index += 4096)
      binary += String.fromCharCode(...bytes.subarray(index, index + 4096));
    return {type, data: {file: `base64://${btoa(binary)}`, name: file.name}};
  }));
}
