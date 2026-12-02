import { primaryAction } from 'ol/events/condition.js';
import LineString from 'ol/geom/LineString.js';

import { isClustered, locationSource } from '../layers/locations.js';
import { formatLength } from '../measure/measureTool.js';
import { createFeatureEditor } from './featureEditor.js';
import { promptForFields } from './propertiesModal.js';

// Modify hit-tests the raw points, so without this check dragging a cluster
// bubble would move one of the locations hidden inside it (#333). Modify
// picks the point closest to the pointer, hence the same lookup here.
function canDragLocation(evt) {
  if (!primaryAction(evt)) return false;
  const closest = locationSource.getClosestFeatureToCoordinate(evt.coordinate);
  return !closest || !isClustered(closest);
}

// Saving overwrites the recorded coordinates, so a drag needs a confirmation
// that names the location and the distance.
function confirmMove(feature, original) {
  const path = new LineString([
    original.getCoordinates(),
    feature.getGeometry().getCoordinates(),
  ]);
  return promptForFields(`Move ${feature.get('identifier')} by ${formatLength(path)}?`, []);
}

// Update-only: reshapes/relocates an existing marker. Drawing a bare point
// with no other context is a poor UX fit versus the existing admin create
// form, so this never allows creating new Location records.
//
// Targets locationSource (the raw, unclustered source), not the rendered
// locationsLayer's Cluster-wrapped source, whose features are the bubbles
// and not the locations to save. Only locations drawn as their own marker
// can be dragged; zoom in until a cluster resolves.
export function createLocationEditor() {
  return createFeatureEditor({
    source: locationSource,
    geomType: 'Point',
    geomFieldName: 'location',
    listUrl: '',
    detailUrl: (id) => `/api/v1/locations/${id}/`,
    allowCreate: false,
    modifyCondition: canDragLocation,
    confirmModify: confirmMove,
  });
}
