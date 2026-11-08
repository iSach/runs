import test from 'node:test';
import assert from 'node:assert/strict';
import {previewRecords, safeMediaUrl, scaleLabel, previewImages} from '../runs-ui/js/previews.js';

test('media paths stay on the protected raster route and never accept external or encoded paths', () => {
  const media = {mediaDir:'/server/media',fileBase:'/file'}, image = {_type:'trackio.image',file_path:'project/run/5/hash.png'};
  assert.equal(safeMediaUrl(image,media),'/file?path=%2Fserver%2Fmedia%2Fproject%2Frun%2F5%2Fhash.png');
  for (const path of ['https://evil/image.png','//evil/image.png','../secret.png','project/%252e%252e/image.png','project/..//secret.png','image.svg','image.html','/root/image.png']) assert.equal(safeMediaUrl({...image,file_path:path},media),null,path);
  assert.equal(safeMediaUrl({...image,file_path:'fixtures/previews/demo.png'},{demo:true}),'./fixtures/previews/demo.png');
  assert.equal(safeMediaUrl(image,{demo:true}),null);
});
test('named and native media are readable without a scientific preview envelope', () => {
  const image = {_type:'trackio.image',file_path:'p/r/5/image.png',caption:'State'};
  const gif = {_type:'trackio.video',file_path:'p/r/5/animation.gif'};
  const video = {_type:'trackio.video',file_path:'p/r/5/rollout.mp4'};
  const result = {rows:[{step:5,metrics:JSON.stringify({_runs_media:{id:'image',name:'plots/state',file:image,caption:'State',metadata:{sample:'v0'}},'plots/state':image})},
    {step:6,log_id:'gif',metrics:JSON.stringify({'rollout/gif':gif})},
    {step:7,log_id:'video',metrics:JSON.stringify({'rollout/video':video})}]};
  const frames = previewRecords(result);
  assert.equal(frames.length,3);
  assert.equal(frames[0].field,'rollout/video');
  const options = {mediaDir:'/server/media',fileBase:'/file'};
  assert.match(previewImages(frames[0],options),/<video.*controls playsinline preload="metadata"/);
  assert.match(previewImages(frames[1],options),/<img/);
  assert.match(previewImages(frames[2],options),/State/);
  assert.ok(safeMediaUrl(gif,options));
  assert.equal(safeMediaUrl({...video,file_path:'../secret.mp4'},options),null);
  assert.equal(safeMediaUrl({...video,file_path:'https://other/movie.mp4'},options),null);
});
test('preview metadata tolerates malformed records and preserves scale and frame context', () => {
  const meta = {id:'one',field:'velocity',unit:'m/s',limits:[-2,2],error_limits:[-.2,.2],images:{prediction:{file_path:'a.png'}},context:{frame:12}};
  const result = {rows:[{step:4,metrics:'{'},{step:2,metrics:JSON.stringify({_runs_preview:meta})},{step:8,metrics:JSON.stringify({_runs_preview:{...meta,id:'two'}})}]};
  const records = previewRecords(result);
  assert.equal(records.length,2); assert.equal(records[0].step,8);
  assert.match(scaleLabel(records[0],'error'),/PRED − REF/);
  assert.match(scaleLabel(records[0],'prediction'),/m\/s/);
  assert.match(scaleLabel({...meta,limits:null,unit:null},'prediction'),/SCALE NOT RECORDED · UNIT UNKNOWN/);
});
