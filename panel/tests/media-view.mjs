import {test} from 'node:test';
import assert from 'node:assert/strict';
import {safeAttachment, renderAttachments} from '../www/media-view.mjs';

test('attachment links are derived from app-owned ids and active documents never preview', () => {
  const id = 'a'.repeat(64);
  assert.equal(safeAttachment({id: '../private', type: 'image'}), null);
  assert.equal(safeAttachment({id, type: 'html'}), null);
  const html = safeAttachment({id, type: 'file', name: '<script>.html', contentType: 'text/html', url: 'javascript:alert(1)'});
  assert.equal(html.url, `/api/cooperation/media/${id}`);
  assert.equal(html.preview, null);
  assert.equal(safeAttachment({id, type: 'image', contentType: 'image/svg+xml'}).preview, null);
  assert.equal(safeAttachment({id, type: 'image', contentType: 'image/png'}).preview, 'img');
});

test('audio/video require an explicit user play action and use safe downloads', () => {
  const doc = {createElement(tag) { return {tag, children: [], append(node) { this.children.push(node); }}; }};
  const box = {children: [], ownerDocument: doc, replaceChildren() {this.children = [];}, append(node) {this.children.push(node);}};
  renderAttachments(box, [{id:'b'.repeat(64),type:'record',contentType:'audio/wav',name:'voice.wav'}]);
  const [audio, link] = box.children[0].children;
  assert.equal(audio.tag, 'audio');
  assert.equal(audio.controls, true);
  assert.equal(audio.preload, 'none');
  assert.equal(audio.autoplay, undefined);
  assert.equal(link.download, 'voice.wav');
  assert.equal(link.textContent, '下载 voice.wav');
  renderAttachments(box, []);
  assert.equal(box.hidden, true);
});
