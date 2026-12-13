import { transectSource } from '../layers/transects.js';
import { createFeatureEditor } from './featureEditor.js';
import { promptForFields } from './propertiesModal.js';

async function fetchAddableStudyAreas() {
  // .../map/ returns a plain (unpaginated) FeatureCollection scoped to
  // accessible projects — simpler and more predictable here than the
  // default list action's GeoJSON+pagination combination.
  const resp = await fetch('/api/v1/study-areas/map/');
  if (!resp.ok) return [];
  const data = await resp.json();
  return (data.features ?? []).map((f) => ({ value: f.id, label: f.properties.label }));
}

export function createTransectEditor() {
  return createFeatureEditor({
    source: transectSource,
    geomType: 'MultiLineString',
    geomFieldName: 'multiline',
    listUrl: '/api/v1/transects/',
    detailUrl: (id) => `/api/v1/transects/${id}/`,
    mapDetailUrl: (id) => `/api/v1/transects/${id}/map/`,
    savedMessage: (p) => `Transect “${p.identifier ?? ''}” saved.`,
    allowCreate: true,
    onNeedProperties: async () => {
      const studyAreas = await fetchAddableStudyAreas();
      if (!studyAreas.length) {
        window.alert('No study areas available — create one first.');
        return null;
      }
      return promptForFields('New transect', [
        { name: 'identifier', label: 'Identifier', maxLength: 40 },
        { name: 'study_area', label: 'Study area', type: 'select', options: studyAreas },
        // Optional in the model (blank=True), so optional here too.
        { name: 'description', label: 'Description', maxLength: 250, required: false },
      ]);
    },
  });
}
