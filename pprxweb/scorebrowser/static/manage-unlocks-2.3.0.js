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
});
