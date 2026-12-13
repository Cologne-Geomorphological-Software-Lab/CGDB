import Draw from 'ol/interaction/Draw.js';
import Modify from 'ol/interaction/Modify.js';
import Snap from 'ol/interaction/Snap.js';
import DoubleClickZoom from 'ol/interaction/DoubleClickZoom.js';

import { map } from '../map/mapInstance.js';
import { geojsonFormat } from '../utils/geojsonFormat.js';
import { getCsrfToken } from '../utils/csrf.js';
import { clearValidationError, showNotice, showValidationError } from './validationErrors.js';

// Same fix as measure/measureTool.js: re-enabling this synchronously inside
// a drawend handler races the same click event finishing the sketch, so the
// map still zooms right as a new feature is drawn. Deferred to the next
// tick instead. Found and shared once for editing — Modify doesn't need
// this (it's drag-based, no dblclick), only Draw.
const doubleClickZoom = map
  .getInteractions()
  .getArray()
  .find((interaction) => interaction instanceof DoubleClickZoom);

/**
 * A shared Draw+Modify+Snap lifecycle wired to one display source and one
 * DRF endpoint. One instance per editable layer (study areas, transects,
 * locations) — never shared across sources.
 *
 * @param {object} opts
 * @param {import('ol/source/Vector.js').default} opts.source - the layer's
 *   own display source (e.g. studyAreaSource) — edits happen in place, on
 *   the same features already shown on the map.
 * @param {string} opts.geomType - OL geometry type for Draw ('Polygon',
 *   'MultiLineString', 'Point').
 * @param {string} opts.geomFieldName - the write serializer's geometry
 *   field name ('geometry', 'multiline', 'location').
 * @param {string} opts.listUrl - POST target for creating a new feature.
 * @param {(id: number) => string} opts.detailUrl - PATCH target for an
 *   existing feature.
 * @param {(id: number) => string} [opts.mapDetailUrl] - GET target for one
 *   feature as the map layer serves it. After a create, its properties
 *   (display names, admin link) replace the bare ones the write API returns,
 *   so the popup of a new feature is as complete as any other.
 * @param {(properties: object) => string} [opts.savedMessage] - notice
 *   shown after a successful create.
 * @param {boolean} opts.allowCreate - false for Location (reshape-only).
 * @param {() => Promise<object|null>} [opts.onNeedProperties] - prompts for
 *   the non-geometry fields a new feature needs (e.g. label/project);
 *   resolves null if the user cancels. Required when allowCreate is true.
 * @param {import('ol/events/condition.js').Condition} [opts.modifyCondition]
 *   - decides on pointer down whether a drag may start. Defaults to OL's own
 *   condition (primary button).
 * @param {(feature: import('ol/Feature.js').default, original: import('ol/geom/Geometry.js').default) => Promise<unknown>} [opts.confirmModify]
 *   - asked before a modified feature is saved; a falsy result restores the
 *   original geometry. Without it, changes save right away.
 */
export function createFeatureEditor({
  source,
  geomType,
  geomFieldName,
  listUrl,
  detailUrl,
  mapDetailUrl,
  savedMessage,
  allowCreate,
  onNeedProperties,
  modifyCondition,
  confirmModify,
}) {
  let drawInteraction = null;
  let modifyInteraction = null;
  let snapInteraction = null;

  // original: the geometry before the edit, required unless isNew.
  async function saveFeature(feature, { isNew, original }) {
    // The map must not keep showing a geometry the server does not have.
    const discardEdit = () => {
      if (isNew) source.removeFeature(feature);
      else feature.setGeometry(original);
    };

    const geometry = geojsonFormat.writeGeometryObject(feature.getGeometry());
    const payload = { [geomFieldName]: geometry };

    if (isNew) {
      const extra = await onNeedProperties();
      if (!extra) {
        source.removeFeature(feature);
        return;
      }
      Object.assign(payload, extra);
    }

    // OpenLayers' GeoJSON reader surfaces a Feature's top-level "id" via
    // getId(), not as a regular property — GeoFeatureModelSerializer places
    // "id" there (not inside "properties"), per the GeoJSON spec.
    const id = feature.getId();
    const url = isNew ? listUrl : detailUrl(id);
    const method = isNew ? 'POST' : 'PATCH';

    try {
      const resp = await fetch(url, {
        method,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCsrfToken(),
        },
        body: JSON.stringify(payload),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        showValidationError(data);
        discardEdit();
        return;
      }
      if (isNew && data.id != null) feature.setId(data.id);
      feature.set('cgdbPending', false);
      clearValidationError();
      if (isNew && data.id != null) await loadMapProperties(feature, data.id);
    } catch {
      showValidationError('Network error — could not save.');
      discardEdit();
    }
  }

  // The feature is saved by now; a failure here only leaves the popup
  // sparse, so it is reported without undoing anything.
  async function loadMapProperties(feature, id) {
    let properties = {};
    if (mapDetailUrl) {
      try {
        const resp = await fetch(mapDetailUrl(id));
        if (resp.ok) properties = (await resp.json()).properties ?? {};
      } catch {
        // Network trouble: keep the bare feature, still say it was saved.
      }
      feature.setProperties(properties);
    }
    if (savedMessage) showNotice(savedMessage({ ...feature.getProperties(), ...properties }));
  }

  function start() {
    modifyInteraction = new Modify({ source, condition: modifyCondition });
    map.addInteraction(modifyInteraction);
    const originals = new Map();
    modifyInteraction.on('modifystart', (evt) => {
      evt.features.forEach((feature) => {
        originals.set(feature, feature.getGeometry().clone());
      });
    });
    modifyInteraction.on('modifyend', (evt) => {
      evt.features.forEach(async (feature) => {
        const original = originals.get(feature);
        if (confirmModify && !(await confirmModify(feature, original))) {
          feature.setGeometry(original);
          return;
        }
        saveFeature(feature, { isNew: false, original });
      });
    });

    if (allowCreate) {
      drawInteraction = new Draw({ source, type: geomType });
      map.addInteraction(drawInteraction);
      drawInteraction.on('drawstart', (evt) => {
        evt.feature.set('cgdbPending', true);
      });
      drawInteraction.on('drawend', (evt) => {
        setTimeout(() => doubleClickZoom?.setActive(true), 0);
        saveFeature(evt.feature, { isNew: true });
      });
      doubleClickZoom?.setActive(false);

      // Added after Draw/Modify, per OL's interaction-ordering requirement.
      snapInteraction = new Snap({ source });
      map.addInteraction(snapInteraction);
    }
  }

  function stop() {
    [drawInteraction, modifyInteraction, snapInteraction].forEach((interaction) => {
      if (interaction) map.removeInteraction(interaction);
    });
    drawInteraction = null;
    modifyInteraction = null;
    snapInteraction = null;
    doubleClickZoom?.setActive(true);
    clearValidationError();
  }

  return { start, stop };
}
