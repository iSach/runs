export function preferenceStore({storage = globalThis.localStorage, demo = false} = {}) {
  const prefix = demo ? 'runs.workspace.demo.v1' : 'runs.workspace.v1';
  function read(suffix, fallback) { try { return JSON.parse(storage.getItem(`${prefix}.${suffix}`)) ?? fallback; } catch { return fallback; } }
  function write(suffix, value) { storage.setItem(`${prefix}.${suffix}`, JSON.stringify(value)); }
  return {
    project(project, defaults = {}) {
      const local = read('projects', {})[project] || {};
      const metrics = Object.fromEntries([...new Set([...Object.keys(defaults.metrics || {}),...Object.keys(local.metrics || {})])].map((key) => [key,{...defaults.metrics?.[key],...local.metrics?.[key]}]));
      return {...defaults,...local,metrics};
    },
    saveProject(project, value) {
      const projects = read('projects', {});
      projects[project] = value;
      write('projects',projects);
    },
    views() { const list = read('views', []); return Array.isArray(list) ? list.filter((v) => typeof v.name === 'string' && validViewHash(v.hash)).slice(0,50) : []; },
    saveView(name, hash) {
      name = name.trim();
      if (!name || name.length > 80 || !validViewHash(hash)) throw new Error('Use a name of 1–80 characters and a Runs page.');
      const views = this.views().filter((view) => view.name !== name);
      if (views.length >= 50) throw new Error('50 saved views reached. Delete one first.');
      write('views',[...views,{name,hash}]);
    },
    deleteView(name) { write('views',this.views().filter((view) => view.name !== name)); },
  };
}
export function validViewHash(hash) {
  return typeof hash === 'string' && hash.length <= 16000 && /^#\/(?:\?|$|(?:run\/[^?]+|compare|fleet|queue|cost)(?:\?|$))/.test(hash) && !/[\u0000-\u001f]/.test(hash);
}
