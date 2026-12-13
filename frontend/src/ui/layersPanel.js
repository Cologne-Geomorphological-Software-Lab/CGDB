import { basemapLayer } from '../map/mapInstance.js';
import { BASEMAPS } from '../map/basemaps.js';
import {
  CLUSTER_LEGEND,
  LITERATURE_LEGEND,
  LOCATION_TYPE_LEGEND,
  STUDY_AREA_LEGEND,
  TRANSECT_LEGEND,
} from '../styles/legendContent.js';
import { esc } from '../utils/esc.js';

function pointSwatch({ shape, fill, stroke }, size = 14) {
  const c = size / 2;
  const r = size / 2 - 1.5;
  if (shape === 'circle') {
    return `<svg width="${size}" height="${size}"><circle cx="${c}" cy="${c}" r="${r}" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/></svg>`;
  }
  if (shape === 'square') {
    return `<svg width="${size}" height="${size}"><rect x="1.5" y="1.5" width="${size - 3}" height="${size - 3}" rx="1" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/></svg>`;
  }
  if (shape === 'diamond') {
    return `<svg width="${size}" height="${size}"><polygon points="${c},1.5 ${size - 1.5},${c} ${c},${size - 1.5} 1.5,${c}" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/></svg>`;
  }
  return `<svg width="${size}" height="${size}"><polygon points="${c},1.5 ${size - 1.5},${size - 1.5} 1.5,${size - 1.5}" fill="${fill}" stroke="${stroke}" stroke-width="1.5"/></svg>`;
}

function clusterSwatch(size = 14) {
  const c = size / 2;
  const r = size / 2 - 0.5;
  return `<svg width="${size}" height="${size}"><circle cx="${c}" cy="${c}" r="${r}" fill="${CLUSTER_LEGEND.fill}" stroke="${CLUSTER_LEGEND.stroke}" stroke-width="1.5"/><text x="${c}" y="${c + 3.5}" text-anchor="middle" font-size="7" fill="#fff" font-weight="700">n</text></svg>`;
}

function lineSwatch({ stroke, dash }, width = 24, height = 14) {
  const dashAttr = dash ? ' stroke-dasharray="5,3"' : '';
  return `<svg width="${width}" height="${height}"><line x1="0" y1="${height / 2}" x2="${width}" y2="${height / 2}" stroke="${stroke}" stroke-width="2"${dashAttr}/></svg>`;
}

function areaSwatch({ fill, stroke }, width = 24, height = 14) {
  return `<svg width="${width}" height="${height}"><rect x="0" y="${height / 2 - 3}" width="${width}" height="6" fill="${fill}" stroke="${stroke}" stroke-width="1.2"/></svg>`;
}

function legendRow(swatchHtml, label) {
  return `<div class="cgdb-legend-row">${swatchHtml}<span>${esc(label)}</span></div>`;
}

function populateInlineSwatches() {
  const studyAreaEl = document.querySelector('[data-swatch="study_areas"]');
  if (studyAreaEl) studyAreaEl.innerHTML = areaSwatch(STUDY_AREA_LEGEND, 18, 14);

  const transectEl = document.querySelector('[data-swatch="transects"]');
  if (transectEl) transectEl.innerHTML = lineSwatch(TRANSECT_LEGEND, 18, 14);
}

function populateExpandableLegends() {
  const locationsLegend = document.querySelector('[data-legend-for="locations"]');
  if (locationsLegend) {
    const rows = [
      ...LOCATION_TYPE_LEGEND.map((entry) => legendRow(pointSwatch(entry), entry.label)),
      legendRow(pointSwatch({ ...LITERATURE_LEGEND, shape: 'circle' }), LITERATURE_LEGEND.label),
      legendRow(clusterSwatch(), CLUSTER_LEGEND.label),
    ];
    locationsLegend.innerHTML = rows.join('');
  }
}

function wireLegendToggles() {
  document.querySelectorAll('[data-legend-toggle]').forEach((btn) => {
    const key = btn.dataset.legendToggle;
    const panel = document.querySelector(`[data-legend-for="${key}"]`);
    if (!panel) return;
    btn.addEventListener('click', () => {
      const opening = panel.hidden;
      panel.hidden = !opening;
      btn.classList.toggle('expanded', opening);
      btn.setAttribute('aria-expanded', String(opening));
    });
  });
}

function wireBasemapChoice() {
  document.querySelectorAll('input[name="basemap"]').forEach((radio) => {
    radio.addEventListener('change', () => {
      if (radio.checked) basemapLayer.setSource(BASEMAPS[radio.value]);
    });
  });
}

function collapseLegend(key) {
  const panel = document.querySelector(`[data-legend-for="${key}"]`);
  const btn = document.querySelector(`[data-legend-toggle="${key}"]`);
  if (panel) panel.hidden = true;
  if (btn) {
    btn.classList.remove('expanded');
    btn.setAttribute('aria-expanded', 'false');
  }
}

function wireLayerVisibility(layerMap) {
  document.querySelectorAll('[data-layer]').forEach((input) => {
    input.addEventListener('change', () => {
      const key = input.dataset.layer;
      layerMap[key].setVisible(input.checked);
      // An opacity slider only means something while its layer is shown.
      const slider = document.querySelector(`[data-opacity-for="${key}"]`);
      if (slider) slider.hidden = !input.checked;
      // Overlay legends describe what is on the map; collapse them with it.
      if (!input.checked && slider) collapseLegend(key);
    });
  });

  document.querySelectorAll('.ls-opacity').forEach((slider) => {
    slider.addEventListener('input', () => {
      layerMap[slider.dataset.opacityFor].setOpacity(Number(slider.value));
    });
  });
}

// Turns a layer on through its checkbox, so the panel, the slider and the
// layer stay in step. Used by the search when a hit is on a hidden layer.
export function showLayer(key) {
  const input = document.querySelector(`[data-layer="${key}"]`);
  if (!input || input.checked) return;
  input.checked = true;
  input.dispatchEvent(new Event('change'));
}

export function setLayerLoading(layerKey, isLoading) {
  const spinner = document.querySelector(`[data-spinner="${layerKey}"]`);
  if (!spinner) return;
  spinner.toggleAttribute('hidden', !isLoading);
}

// Keep in sync with the responsive breakpoint in styles/dashboard.css.
const NARROW_SCREEN = 768;

// The panel floats over the map. It starts open where there is room for it
// and closed on narrow screens, where it would cover most of the map.
function wirePanelToggle(toggleBtn) {
  const panel = document.getElementById('cgdb-layers');
  const closeBtn = document.getElementById('cgdb-layers-close');
  if (!panel || !toggleBtn) return;
  toggleBtn.setAttribute('aria-controls', 'cgdb-layers');

  function setOpen(open) {
    panel.hidden = !open;
    toggleBtn.setAttribute('aria-expanded', String(open));
    toggleBtn.classList.toggle('active', open);
  }

  setOpen(window.innerWidth > NARROW_SCREEN);
  toggleBtn.addEventListener('click', () => setOpen(panel.hidden));
  closeBtn?.addEventListener('click', () => {
    setOpen(false);
    toggleBtn.focus();
  });
  panel.addEventListener('keydown', (evt) => {
    if (evt.key !== 'Escape') return;
    setOpen(false);
    toggleBtn.focus();
  });
}

export function initLayersPanel(layerMap, toggleBtn) {
  populateInlineSwatches();
  populateExpandableLegends();
  wireLegendToggles();
  wireBasemapChoice();
  wireLayerVisibility(layerMap);
  wirePanelToggle(toggleBtn);
}
