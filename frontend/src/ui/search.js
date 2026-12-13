import Feature from 'ol/Feature.js';
import VectorLayer from 'ol/layer/Vector.js';
import VectorSource from 'ol/source/Vector.js';
import { getCenter } from 'ol/extent.js';
import { fromLonLat, transformExtent } from 'ol/proj.js';
import Stroke from 'ol/style/Stroke.js';
import Style from 'ol/style/Style.js';
import CircleStyle from 'ol/style/Circle.js';

import { map } from '../map/mapInstance.js';
import { locationSource } from '../layers/locations.js';
import { studyAreaSource } from '../layers/studyAreas.js';
import { transectSource } from '../layers/transects.js';
import { activeFilterCount } from './filters.js';
import { showLayer } from './layersPanel.js';
import { hidePopup, popupHtmlFor, showPopup } from './popup.js';
import { debounce } from '../utils/debounce.js';
import { esc } from '../utils/esc.js';

// Two kinds of search (#247):
// - Our own data is searched in the browser, in the features the map has
//   already loaded. The API decided what this user may see, so the search
//   cannot show anything the map would not. Locations hidden by the filter
//   are not searched.
// - Places come from Nominatim (OpenStreetMap's geocoder), only when the user
//   asks for them: a query sent there leaves our server, and Nominatim's
//   usage policy forbids search-as-you-type.
const NOMINATIM_URL = 'https://nominatim.openstreetmap.org/search';
const MAX_HITS_PER_KIND = 10;

const KINDS = [
  { layerKey: 'locations', label: 'Location', source: locationSource, nameOf: (p) => p.identifier },
  { layerKey: 'study_areas', label: 'Study area', source: studyAreaSource, nameOf: (p) => p.label },
  { layerKey: 'transects', label: 'Transect', source: transectSource, nameOf: (p) => p.identifier },
];

// Marks the chosen hit until the next search or a click on the map.
const highlightSource = new VectorSource();
const highlightStroke = new Stroke({ color: '#facc15', width: 4 });
const highlightLayer = new VectorLayer({
  source: highlightSource,
  style: new Style({
    stroke: highlightStroke,
    image: new CircleStyle({ radius: 11, stroke: highlightStroke }),
  }),
  zIndex: 20,
});
map.addLayer(highlightLayer);

function clearHighlight() {
  highlightSource.clear();
}

function searchOwnData(query) {
  const q = query.toLowerCase();
  const hits = [];
  KINDS.forEach((kind) => {
    const matches = [];
    kind.source.getFeatures().forEach((feature) => {
      const name = kind.nameOf(feature.getProperties());
      if (!name) return;
      const pos = String(name).toLowerCase().indexOf(q);
      if (pos === -1) return;
      matches.push({ kind, feature, name: String(name), startsWith: pos === 0 });
    });
    matches.sort((a, b) => b.startsWith - a.startsWith || a.name.localeCompare(b.name));
    hits.push(...matches.slice(0, MAX_HITS_PER_KIND));
  });
  return hits;
}

// Where to open the popup: on the geometry itself, never at the center of a
// bounding box that may lie outside a curved polygon or line.
function anchorOf(geometry) {
  switch (geometry.getType()) {
    case 'Point':
      return geometry.getCoordinates();
    case 'Polygon':
      return geometry.getInteriorPoint().getCoordinates();
    case 'MultiPolygon':
      return geometry.getInteriorPoints().getPoint(0).getCoordinates();
    case 'LineString':
      return geometry.getCoordinateAt(0.5);
    case 'MultiLineString':
      return geometry.getLineString(0).getCoordinateAt(0.5);
    default:
      return getCenter(geometry.getExtent());
  }
}

function goToHit({ kind, feature }) {
  showLayer(kind.layerKey);
  const geometry = feature.getGeometry();
  clearHighlight();
  highlightSource.addFeature(new Feature(geometry.clone()));
  const isPoint = geometry.getType() === 'Point';
  map.getView().fit(geometry.getExtent(), {
    maxZoom: isPoint ? 14 : 17,
    padding: [60, 60, 60, 60],
    duration: 400,
  });
  showPopup(anchorOf(geometry), popupHtmlFor(kind.layerKey, feature.getProperties()));
}

async function geocode(query) {
  const url = `${NOMINATIM_URL}?format=json&limit=5&q=${encodeURIComponent(query)}`;
  const resp = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!resp.ok) throw new Error(`Nominatim HTTP ${resp.status}`);
  return resp.json();
}

function goToPlace(place) {
  clearHighlight();
  hidePopup();
  const view = map.getView();
  if (place.boundingbox) {
    // Nominatim: [south, north, west, east] as strings.
    const [south, north, west, east] = place.boundingbox.map(Number);
    const extent = transformExtent([west, south, east, north], 'EPSG:4326', view.getProjection());
    view.fit(extent, { maxZoom: 15, padding: [40, 40, 40, 40], duration: 400 });
  } else {
    view.animate({ center: fromLonLat([Number(place.lon), Number(place.lat)]), zoom: 12, duration: 400 });
  }
}

export function initSearch(toggleBtn) {
  const container = document.getElementById('cgdb-search');
  const input = document.getElementById('cgdb-search-input');
  const resultsEl = document.getElementById('cgdb-search-results');
  const statusEl = document.getElementById('cgdb-search-status');
  if (!container || !input || !resultsEl || !statusEl || !toggleBtn) return;

  let ownHits = [];
  let renderedQuery = '';
  // Only the answer to the latest place search may be shown.
  let placeRequest = 0;

  function clearResults() {
    ownHits = [];
    renderedQuery = '';
    placeRequest += 1;
    resultsEl.innerHTML = '';
    statusEl.textContent = '';
  }

  function show() {
    container.hidden = false;
    toggleBtn.setAttribute('aria-expanded', 'true');
    input.focus();
  }
  function hide() {
    container.hidden = true;
    toggleBtn.setAttribute('aria-expanded', 'false');
    input.value = '';
    clearResults();
    clearHighlight();
  }

  function renderPlaces(groupEl, places) {
    if (!places.length) {
      groupEl.querySelector('.search-places').innerHTML =
        '<p class="search-empty">No places found.</p>';
      return;
    }
    const items = places
      .map(
        (place, i) =>
          `<li><button type="button" class="search-hit" data-place="${i}">${esc(place.display_name)}</button></li>`,
      )
      .join('');
    groupEl.querySelector('.search-places').innerHTML =
      `<ul class="search-list">${items}</ul><p class="search-credit">&copy; OpenStreetMap contributors</p>`;
    groupEl.querySelectorAll('[data-place]').forEach((btn) => {
      btn.addEventListener('click', () => goToPlace(places[Number(btn.dataset.place)]));
    });
  }

  async function searchPlaces(groupEl, query) {
    placeRequest += 1;
    const request = placeRequest;
    groupEl.querySelector('.search-places').innerHTML = '<p class="search-empty">Searching…</p>';
    try {
      const places = await geocode(query);
      if (request !== placeRequest) return;
      renderPlaces(groupEl, places);
    } catch {
      if (request !== placeRequest) return;
      groupEl.querySelector('.search-places').innerHTML =
        '<p class="search-empty">The place search failed. Try again.</p>';
    }
  }

  function render(query) {
    clearResults();
    if (!query) return;
    renderedQuery = query;
    ownHits = searchOwnData(query);

    const ownItems = ownHits
      .map(
        (hit, i) =>
          `<li><button type="button" class="search-hit" data-hit="${i}"><span>${esc(hit.name)}</span><span class="search-kind">${hit.kind.label}</span></button></li>`,
      )
      .join('');
    const ownGroup = ownHits.length
      ? `<ul class="search-list">${ownItems}</ul>`
      : '<p class="search-empty">No location, study area or transect matches.</p>';
    const filterNote = activeFilterCount()
      ? '<p class="search-empty">Only locations that match the filter are searched.</p>'
      : '';

    resultsEl.innerHTML = `
      <div class="search-group">
        <h3 class="search-group-title">In this database</h3>
        ${ownGroup}${filterNote}
      </div>
      <div class="search-group" data-group="places">
        <h3 class="search-group-title">Places</h3>
        <div class="search-places">
          <button type="button" class="search-osm">Search places on OpenStreetMap</button>
        </div>
      </div>`;

    resultsEl.querySelectorAll('[data-hit]').forEach((btn) => {
      btn.addEventListener('click', () => goToHit(ownHits[Number(btn.dataset.hit)]));
    });
    const placesGroup = resultsEl.querySelector('[data-group="places"]');
    placesGroup
      .querySelector('.search-osm')
      .addEventListener('click', () => searchPlaces(placesGroup, query));

    const n = ownHits.length;
    statusEl.textContent = n === 1 ? '1 match in this database.' : `${n} matches in this database.`;
  }

  // Skips a query already shown, so a late call after Enter does not wipe
  // the place results Enter asked for.
  const renderDebounced = debounce(() => {
    const query = input.value.trim();
    if (query !== renderedQuery) render(query);
  }, 200);

  toggleBtn.setAttribute('aria-controls', 'cgdb-search');
  toggleBtn.setAttribute('aria-expanded', 'false');
  toggleBtn.addEventListener('click', () => {
    if (container.hidden) show();
    else hide();
  });

  input.addEventListener('input', renderDebounced);
  container.addEventListener('keydown', (evt) => {
    if (evt.key === 'Escape') {
      hide();
      toggleBtn.focus();
    }
  });
  input.addEventListener('keydown', (evt) => {
    if (evt.key !== 'Enter') return;
    evt.preventDefault();
    const query = input.value.trim();
    if (!query) return;
    // Enter takes the best match in our own data. Without one it asks for
    // places, which is the explicit request the place search waits for.
    render(query);
    if (ownHits.length) {
      goToHit(ownHits[0]);
    } else {
      searchPlaces(resultsEl.querySelector('[data-group="places"]'), query);
    }
  });

  map.on('click', clearHighlight);
}
