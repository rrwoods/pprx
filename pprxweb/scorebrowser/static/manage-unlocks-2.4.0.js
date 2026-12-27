function getCookie(name) {
    let cookieValue = null;
    if (document.cookie && document.cookie !== '') {
        const cookies = document.cookie.split(';');
        for (let i = 0; i < cookies.length; i++) {
            const cookie = cookies[i].trim();
            if (cookie.substring(0, name.length + 1) === (name + '=')) {
                cookieValue = decodeURIComponent(cookie.substring(name.length + 1));
                break;
            }
        }
    }
    return cookieValue;
}

const DIFFICULTY_NAMES = ['Beginner', 'Basic', 'Difficult', 'Expert', 'Challenge'];
const SEARCH_DEBOUNCE_MS = 1000;

$(document).ready(function () {
    const csrfToken = getCookie('csrftoken');

    function closeEditor(cell) {
        cell.find('.rename-editor').prop('hidden', true);
        cell.find('.rename-error').text('');
        cell.find('.rename-label, .rename-toggle').prop('hidden', false);
    }

    function submitRename(cell) {
        const url = cell.find('.rename-toggle').data('rename-url');
        const input = cell.find('.rename-input');
        const errorEl = cell.find('.rename-error');
        const label = cell.find('.rename-label');

        $.ajax({
            url: url,
            type: 'POST',
            headers: {'X-CSRFToken': csrfToken},
            data: {name: input.val()},
        }).done(function (data) {
            label.text(data.name);
            const eventId = label.data('rename-target-event-id');
            if (eventId) {
                $(`select[name="event_id"] option[value="${eventId}"]`).text(data.name);
            }
            closeEditor(cell);
        }).fail(function (xhr) {
            const msg = (xhr.responseJSON && xhr.responseJSON.error) ? xhr.responseJSON.error : 'Rename failed.';
            errorEl.text(msg);
        });
    }

    $(document).on('click', '.rename-toggle', function () {
        const cell = $(this).closest('.rename-cell');
        const label = cell.find('.rename-label');
        cell.find('.rename-label, .rename-toggle').prop('hidden', true);
        cell.find('.rename-error').text('');
        cell.find('.rename-input').val(label.text());
        cell.find('.rename-editor').prop('hidden', false);
        cell.find('.rename-input').trigger('focus').trigger('select');
    });

    $(document).on('click', '.rename-cancel', function () {
        closeEditor($(this).closest('.rename-cell'));
    });

    $(document).on('click', '.rename-save', function () {
        submitRename($(this).closest('.rename-cell'));
    });

    $(document).on('keydown', '.rename-input', function (event) {
        if (event.key === 'Enter') {
            event.preventDefault();
            submitRename($(this).closest('.rename-cell'));
        } else if (event.key === 'Escape') {
            event.preventDefault();
            closeEditor($(this).closest('.rename-cell'));
        }
    });

    $(document).on('submit', 'form.confirm-delete-form', function (event) {
        const message = $(this).data('confirm-message');
        if (message && !window.confirm(message)) {
            event.preventDefault();
        }
    });

    const searchInput = $('#visible-chart-search');
    if (searchInput.length) {
        const searchUrl = searchInput.data('search-url');
        const statusEl = $('#visible-chart-search-status');
        const resultsEl = $('#visible-chart-search-results');
        const gridBody = $('#add-task tbody');
        const addedSongIds = new Set();
        let searchTimer = null;
        let activeRequest = null;
        let lastQuery = '';
        let lastResults = [];

        function abortActiveRequest() {
            if (activeRequest) {
                activeRequest.abort();
                activeRequest = null;
            }
        }

        function renderSearchResults(songs, truncated) {
            lastResults = songs;
            resultsEl.empty();

            if (!songs.length) {
                statusEl.text('No matching visible charts.');
                return;
            }

            statusEl.text(truncated ? `Showing first ${songs.length} matches — refine your search.` : '');
            const list = $('<ul>');
            songs.forEach(function (song) {
                const isAdded = addedSongIds.has(song.song_id);
                const item = $('<li>');
                item.append($('<span>').text(song.title));
                item.append(' ');
                const addBtn = $('<button>', {
                    type: 'button',
                    class: 'add-visible-song-btn',
                    text: isAdded ? 'Added' : 'Add',
                    disabled: isAdded,
                }).attr('data-song-id', song.song_id);
                item.append(addBtn);
                list.append(item);
            });
            resultsEl.append(list);
        }

        function runSearch(query) {
            abortActiveRequest();
            lastQuery = query;
            statusEl.text('Searching...');

            const request = $.getJSON(searchUrl, {q: query});
            activeRequest = request;
            request.done(function (data) {
                if (activeRequest !== request) {
                    return;
                }
                renderSearchResults(data.songs || [], Boolean(data.truncated));
            }).fail(function (xhr, status) {
                if (status !== 'abort' && activeRequest === request) {
                    lastQuery = '';
                    statusEl.text('Search failed.');
                }
            }).always(function () {
                if (activeRequest === request) {
                    activeRequest = null;
                }
            });
        }

        searchInput.on('input', function () {
            clearTimeout(searchTimer);
            const query = $(this).val().trim();
            if (!query) {
                abortActiveRequest();
                lastQuery = '';
                lastResults = [];
                statusEl.text('');
                resultsEl.empty();
                return;
            }
            if (query === lastQuery && activeRequest === null) {
                return;
            }
            searchTimer = setTimeout(function () {
                runSearch(query);
            }, SEARCH_DEBOUNCE_MS);
        });

        searchInput.on('keydown', function (event) {
            if (event.key === 'Enter') {
                event.preventDefault();
                clearTimeout(searchTimer);
                const query = $(this).val().trim();
                if (query && query !== lastQuery) {
                    runSearch(query);
                }
            }
        });

        resultsEl.on('click', '.add-visible-song-btn', function () {
            const songId = $(this).attr('data-song-id');
            if (!songId || addedSongIds.has(songId)) {
                return;
            }
            const song = lastResults.find(function (s) {
                return s.song_id === songId;
            });
            if (!song) {
                return;
            }

            addedSongIds.add(songId);
            const row = $('<tr>').attr('data-visible-song-id', songId);
            const titleCell = $('<td>', {class: 'song-title'});
            titleCell.append($('<span>').text(song.title));
            titleCell.append(' ');
            titleCell.append($('<button>', {
                type: 'button',
                class: 'remove-visible-song-btn',
                text: 'Remove',
            }));
            row.append(titleCell);

            for (let i = 0; i < DIFFICULTY_NAMES.length; i++) {
                const cell = $('<td>');
                const chartId = song.charts[i];
                if (chartId) {
                    const label = $('<label>');
                    label.append($('<input>', {type: 'checkbox', name: String(chartId)}));
                    label.append(' ' + DIFFICULTY_NAMES[i]);
                    cell.append(label);
                }
                row.append(cell);
            }

            gridBody.append(row);
            $(this).prop('disabled', true).text('Added');
        });

        gridBody.on('click', '.remove-visible-song-btn', function () {
            const row = $(this).closest('tr[data-visible-song-id]');
            const songId = row.attr('data-visible-song-id');
            if (!songId) {
                return;
            }
            addedSongIds.delete(songId);
            row.remove();
            resultsEl.find('.add-visible-song-btn').filter(function () {
                return $(this).attr('data-song-id') === songId;
            }).prop('disabled', false).text('Add');
        });
    }
});
