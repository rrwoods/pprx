function formatAge(timestamp) {
	if (!timestamp) {
		return ''
	}
	var seconds = Math.max(0, Math.floor(Date.now() / 1000) - timestamp)
	if (seconds < 60) {
		return 'just now'
	}
	var minutes = Math.floor(seconds / 60)
	if (minutes < 60) {
		return `${minutes}m ago`
	}
	var hours = Math.floor(minutes / 60)
	if (hours < 24) {
		return `${hours}h ago`
	}
	var days = Math.floor(hours / 24)
	if (days < 30) {
		return `${days}d ago`
	}
	var months = Math.floor(days / 30)
	if (months < 12) {
		return `${months}mo ago`
	}
	var years = Math.floor(days / 365)
	return `${years}y ago`
}

function escapeHtml(text) {
	return $('<div>').text(text).html()
}

$(document).ready(function() {
	var csrfToken = $('input[name=csrfmiddlewaretoken]').val()
	var candidates = JSON.parse(document.getElementById('initial-candidates-data').textContent)
	var history = JSON.parse(document.getElementById('oops-history-data').textContent)
	var activeFilter = 'recent'
	var pendingItem = null
	var searchTimer = null
	var dialog = document.getElementById('oops-confirm-dialog')

	function showStatus(message, isError) {
		var el = $('#oops-status')
		el.removeClass('user-message error-message')
			.addClass(isError ? 'error-message' : 'user-message')
			.text(message)
			.prop('hidden', false)
	}

	function renderCandidates() {
		var list = $('#oops-candidate-list')
		if (!candidates.length) {
			list.html('<div class="oops-empty">No matching scores.</div>')
			return
		}
		var html = candidates.map(function(item) {
			var age = formatAge(item.timestamp)
			var agePart = age ? ` · ${escapeHtml(age)}` : ''
			return `
				<div class="oops-row">
					<div class="oops-row-info">
						<div class="oops-song-title">${escapeHtml(item.song_title)}</div>
						<div class="oops-row-meta">${escapeHtml(item.difficulty)} ${item.rating} · <strong>${item.score.toLocaleString()}</strong>${agePart}</div>
					</div>
					<button type="button" class="oops-row-btn" data-chart-id="${item.chart_id}">Oops...</button>
				</div>
			`
		}).join('')
		list.html(html)
	}

	function renderHistory() {
		$('#oops-history-count').text(history.length)
		var list = $('#oops-history-list')
		if (!history.length) {
			list.html('<div class="oops-empty">No oopsed scores yet.</div>')
			return
		}
		var html = history.map(function(item) {
			var age = formatAge(item.timestamp)
			var agePart = age ? ` · ${escapeHtml(age)}` : ''
			return `
				<div class="oops-row">
					<div class="oops-row-info">
						<div class="oops-song-title">${escapeHtml(item.song_title)} (${escapeHtml(item.difficulty)} ${item.rating})</div>
						<div class="oops-row-meta">Oopsed ${item.score.toLocaleString()}${agePart}</div>
					</div>
				</div>
			`
		}).join('')
		list.html(html)
	}

	function fetchCandidates() {
		var q = $('#oops-search').val().trim()
		$.getJSON('/scorebrowser/oops_search', { q: q, filter: activeFilter }, function(data) {
			candidates = data.scores || []
			renderCandidates()
		})
	}

	$('#oops-search').on('input', function() {
		clearTimeout(searchTimer)
		searchTimer = setTimeout(fetchCandidates, 150)
	})

	$('.oops-filter-btn').on('click', function() {
		activeFilter = $(this).data('filter')
		$('.oops-filter-btn').removeClass('active')
		$(this).addClass('active')
		fetchCandidates()
	})

	$('#oops-candidate-list').on('click', '.oops-row-btn', function() {
		var chartId = Number($(this).data('chart-id'))
		pendingItem = candidates.find(function(c) { return c.chart_id === chartId })
		if (!pendingItem) {
			return
		}
		$('#oops-dialog-song').html(`<strong>${escapeHtml(pendingItem.song_title)}</strong> (${escapeHtml(pendingItem.difficulty)} ${pendingItem.rating})`)
		$('#oops-dialog-score').text(`Current score: ${pendingItem.score.toLocaleString()}`)
		$('#oops-dialog-restore').text(
			pendingItem.prior_score !== null && pendingItem.prior_score !== undefined
				? `Will restore: ${pendingItem.prior_score.toLocaleString()}`
				: 'No prior score to restore'
		)
		dialog.showModal()
	})

	$('#oops-confirm-cancel').on('click', function() {
		dialog.close()
		pendingItem = null
	})

	$('#oops-confirm-submit').on('click', function() {
		if (!pendingItem) {
			return
		}
		var item = pendingItem
		var submitBtn = $(this)
		submitBtn.prop('disabled', true)

		$.ajax({
			type: 'POST',
			url: '/scorebrowser/mark_score_oops',
			headers: { 'X-CSRFToken': csrfToken },
			data: JSON.stringify({ chart_id: item.chart_id }),
			success: function(resp) {
				dialog.close()
				pendingItem = null
				var restoreText = resp.score > 0
					? `Restored ${resp.score.toLocaleString()}.`
					: 'No prior score existed.'
				showStatus(`Marked ${item.score.toLocaleString()} on ${item.song_title} (${item.difficulty} ${item.rating}) as not yours. ${restoreText}`, false)
				history.unshift({
					chart_id: item.chart_id,
					song_title: item.song_title,
					difficulty: item.difficulty,
					rating: item.rating,
					score: item.score,
					timestamp: item.timestamp,
				})
				renderHistory()
				fetchCandidates()
			},
			error: function() {
				dialog.close()
				pendingItem = null
				showStatus('Could not mark score as oops. Please try again.', true)
			},
			complete: function() {
				submitBtn.prop('disabled', false)
			},
		})
	})

	renderCandidates()
	renderHistory()
})
