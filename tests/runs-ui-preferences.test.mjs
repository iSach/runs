import test from 'node:test';
import assert from 'node:assert/strict';
import {preferenceStore, validViewHash} from '../runs-ui/js/preferences.js';
import {metricDefinition, selectedRunMetric} from '../runs-ui/js/metrics.js';

test('project defaults stay scoped, recorded units and goals remain authoritative', () => {
  const records = new Map(), storage = {getItem:key => records.get(key),setItem:(key,value) => records.set(key,value)};
  const prefs = preferenceStore({storage});
  prefs.saveProject('p',{defaultMetric:'val/rmse',metrics:{'val/rmse':{unit:'cm',direction:'max',pinned:true}}});
  const run = {logs:[{step:1,'val/rmse':2,'loss':3}],config:{runs_meta:{metrics:{'val/rmse':{unit:'m',direction:'min'}}}},projectSettings:prefs.project('p')};
  assert.equal(selectedRunMetric(run).key,'val/rmse');
  assert.equal(selectedRunMetric(run,'loss').key,'loss');
  assert.equal(metricDefinition(run,'val/rmse').unit,'m');
  assert.equal(metricDefinition(run,'val/rmse').direction,'min');
  assert.equal(prefs.project('q').defaultMetric,undefined);
  assert.equal(preferenceStore({storage,demo:true}).project('p').defaultMetric,undefined);
  assert.equal(metricDefinition({config:{},projectSettings:{metrics:{loss:{direction:null}}}},'loss').direction,null);
});
test('saved views preserve route parameters, reject external URLs and survive reload', () => {
  const records = new Map(), storage = {getItem:key => records.get(key),setItem:(key,value) => records.set(key,value)};
  const prefs = preferenceStore({storage}), hash = '#/compare?runs=a%3Ab%3A0&m=metric%3Aval%2Frmse&step=7&baseline=b&hidden=1';
  prefs.saveView('validation',hash);
  assert.equal(preferenceStore({storage}).views()[0].hash,hash);
  prefs.saveView('validation','#/?q=run&project=NeuralMPM');
  assert.equal(prefs.views().length,1);
  assert.throws(() => prefs.saveView('bad','https://other.example/'));
  assert.equal(validViewHash('#/../outside'),false);
  prefs.deleteView('validation'); assert.equal(prefs.views().length,0);
});
