/*
 * Keep project and location of the sample form in step (#270).
 *
 * - The location list offers only locations of the chosen project.
 * - Choosing a location fills in its project.
 * - Choosing another project clears a location of a different project.
 *
 * The server checks all of this again; the script only saves the user
 * a refused form.
 */
'use strict';
{
    const $ = django.jQuery;
    const base = window.location.pathname.match(/^.*\/field_data\/sample\//);

    function projectOfLocation(locationId) {
        return $.getJSON(`${base[0]}location-project/${locationId}/`);
    }

    // Add the chosen project to the location autocomplete request.
    $.ajaxPrefilter(function(options) {
        if (typeof options.data !== 'string') {
            return;
        }
        const params = new URLSearchParams(options.data);
        const project = $('#id_project').val();
        if (
            params.get('model_name') === 'sample' &&
            params.get('field_name') === 'location' &&
            project
        ) {
            params.set('project', project);
            options.data = params.toString();
        }
    });

    function onLocationChosen(event) {
        const locationId = event.params.data.id;
        projectOfLocation(locationId).done(function(project) {
            const $project = $('#id_project');
            if (!project.id || String(project.id) === $project.val()) {
                return;
            }
            if (!$project.find(`option[value="${project.id}"]`).length) {
                $project.append(new Option(project.text, project.id));
            }
            $project.val(String(project.id)).trigger('change');
        });
    }

    function onProjectChosen(event) {
        const projectId = String(event.params.data.id);
        const $location = $('#id_location');
        const locationId = $location.val();
        if (!locationId) {
            return;
        }
        projectOfLocation(locationId).done(function(project) {
            if (project.id && String(project.id) !== projectId) {
                $location.val(null).trigger('change');
            }
        });
    }

    $(function() {
        if (!base) {
            return;
        }
        $('#id_location').on('select2:select', onLocationChosen);
        $('#id_project').on('select2:select', onProjectChosen);
    });
}
