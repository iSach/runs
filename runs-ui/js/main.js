import { createApi } from './api.js';

const demo = new URLSearchParams(location.search).get('demo') === '1';
const api = createApi({ demo });
const mode = document.getElementById('mode');
const list = document.getElementById('projects');

async function refresh() {
  mode.textContent = 'Loading…';
  list.replaceChildren();
  try {
    const projects = (await api.getAllProjects()).filter((project) => !project.startsWith('_'));
    mode.textContent = demo ? 'DEMO · synthetic data' : 'LIVE · connected to Trackio';
    for (const project of projects) {
      const item = document.createElement('li');
      item.textContent = project;
      list.append(item);
    }
    if (!projects.length) mode.textContent += ' · no projects found';
  } catch (error) {
    mode.textContent = `Unable to load projects: ${error.message}`;
  }
}
document.getElementById('retry').addEventListener('click', refresh);
refresh();
