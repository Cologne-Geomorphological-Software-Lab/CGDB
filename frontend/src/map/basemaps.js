import XYZ from 'ol/source/XYZ.js';

// Only providers that serve tiles without a key and allow this use:
// - Esri World Imagery has real imagery up to zoom 19 in the regions we
//   checked (Cologne, Atacama); above that OpenLayers enlarges zoom-19 tiles.
// - OpenTopoMap (CC-BY-SA) up to 17.
// CARTO answered every request with an "API KEY REQUIRED" tile, and Google's
// mt0 tile URL is not a public API, so both were removed (#341).
export const BASEMAPS = {
  esri_sat: new XYZ({
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    maxZoom: 19,
    attributions:
      'Powered by <a href="https://www.esri.com">Esri</a> &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community',
  }),
  topo: new XYZ({
    url: 'https://tile.opentopomap.org/{z}/{x}/{y}.png',
    maxZoom: 17,
    attributions:
      'Map data: &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, SRTM &mdash; Map style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (<a href="https://creativecommons.org/licenses/by-sa/3.0/">CC-BY-SA</a>)',
  }),
};
