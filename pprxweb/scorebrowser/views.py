from collections import OrderedDict
from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, PasswordResetForm
from django.contrib.auth.models import User as DjangoUser
from django.contrib.sites.shortcuts import get_current_site
from django.core.mail import EmailMessage
from django.db import transaction
from django.db.models import Count, Max
from django.db.models.functions import Lower
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.csrf import csrf_exempt
from numpy import interp
from pprxweb.settings import get_current_version_id
from .forms import SetPasswordForm, UpdateEmailForm, UserRegistrationForm
from .models import *
from .synchronization import (
	SynchronizationOutcome,
	is_synchronization_in_progress,
	refresh_user,
	synchronize,
)
from .tokens import ACCOUNT_ACTIVATION_TOKEN_GENERATOR
import json
import math
import re
import requests
import traceback



DIFFICULTY_NAMES = ['Beginner', 'Basic', 'Difficult', 'Expert', 'Challenge']


def hello(request):
	return render(request, 'scorebrowser/hello.html')

def howto(request):
	return render(request, 'scorebrowser/howto.html')

def register(request):
	if request.user.is_authenticated:
		return redirect('/')

	if request.method == 'POST':
		form = UserRegistrationForm(request.POST)
		if form.is_valid():
			django_user = form.save(commit=False)
			django_user.is_active = False
			django_user.save()
			if activate_email(request, django_user, form.cleaned_data.get('email')):
				return render(request, 'scorebrowser/check_your_email.html', {'message_type': 'an activation message'})
			else:
				return render(request, 'scorebrowser/activation_error.html', {
					'error_message': "Couldn't send email -- make sure you typed the address correctly."
				})

	return render(request, 'scorebrowser/register.html', {'form': UserRegistrationForm()})

def activate_email(request, django_user, email):
	message = render_to_string('scorebrowser/activate_account.html', {
		'username': django_user.username,
		'domain': get_current_site(request).domain,
		'uid': urlsafe_base64_encode(force_bytes(django_user.pk)),
		'token': ACCOUNT_ACTIVATION_TOKEN_GENERATOR.make_token(django_user),
		'protocol': 'https' if request.is_secure() else 'http',
	})

	email = EmailMessage('Activate your PPR X account', message, to=[email])
	return email.send()

def activate(request, uidb64, token):
	try:
		uid = force_str(urlsafe_base64_decode(uidb64))
		django_user = DjangoUser.objects.get(pk=uid)

		if ACCOUNT_ACTIVATION_TOKEN_GENERATOR.check_token(django_user, token):
			django_user.is_active = True
			django_user.save()
			login(request, django_user)

			# if this activation was part of registration, they now need to link their sanbai
			# if this activation was post-registration, they probably already have done that
			if User.objects.filter(django_user=django_user).exists():
				return render(request, 'scorebrowser/loggedin.html')
			return redirect('link_sanbai')

	except:
		pass  # just fall through to error case below.

	return render(request, 'scorebrowser/activation_error.html', {
		'error_message': 'You clicked an invalid or expired activation link.'
	})

def login_user(request):
	# this creates a bit of metaprogramming i'm not sure how to avoid --
	# whenever we add a new `@login_required` endpoint, it needs to be in this list.
	allowed_next = [
		'/scorebrowser/',
		'/scorebrowser/link_sanbai',
		'/scorebrowser/update_email_form',
		'/scorebrowser/update_password',
		'/scorebrowser/landing',
		'/scorebrowser/unlocks',
		'/scorebrowser/scores',
	]
	allowed_next_patterns = [
		'/scorebrowser/scores/\\d+',
	]
	if request.method == 'POST':
		print("login_user: getting filled authn form")
		form = AuthenticationForm(request, data=request.POST)
		print("login_user: checking form")
		if form.is_valid():
			print("login_user: form is valid, getting django user")
			django_user = form.get_user()
			print("login_user: got django user {}, logging in".format(django_user.username))
			login(request, django_user)

			print("login_user: logged in, getting PPR X user")
			users = User.objects.filter(django_user=django_user)
			print("login_user: got PPR X user, determining redirect")
			next_url = request.POST.get('next')
			print("login_user: attempting redirect to {}".format(next_url))
			if (not next_url) or ((next_url not in allowed_next) and (not any(re.match(re.compile(p), next_url) for p in allowed_next_patterns))):
				print("login_user: that redirect isn't allowed; going to landing instead")
				next_url = 'landing'
			print("login_user: performing redirect")
			return redirect(next_url) if users else redirect('link_sanbai')
	else:
		print("login_user: getting empty authn form")
		form = AuthenticationForm(request)

	print("login_user: presenting login.html")
	return render(request, 'scorebrowser/login.html', {'form': form})

@login_required(login_url='login')
def link_sanbai(request):
	return render(request, 'scorebrowser/link_sanbai.html', {'client_id': settings.CLIENT_ID})

def finish_link(request):
	if 'code' not in request.GET:
		return HttpResponse("Couldn't log in, unknown error :/")
	player_id = request.GET.get('player_id')
	user = User.objects.filter(player_id=player_id).first()
	if user is None:
		user = User(player_id=player_id)
	user.django_user = request.user
	user.save()

	auth_response = requests.post('https://3icecream.com/oauth/token', data={
		'client_id': settings.CLIENT_ID,
		'client_secret': settings.CLIENT_SECRET,
		'grant_type': 'authorization_code',
		'code': request.GET.get('code'),
		'redirect_uri': request.build_absolute_uri(reverse('finish_link')),
	})
	if auth_response.status_code != 200:
		return HttpResponse("Got {} from 3icecream auth token request; can't proceed.  3icecream error follows.<hr />{}".format(auth_response.status_code, auth_response.text))

	response_json = auth_response.json()
	user.access_token = response_json['access_token']
	user.refresh_token = response_json['refresh_token']
	user.reauth = False
	user.save()

	if settings.WEBHOOK_ID and not user.webhooked:
		hook_response = register_webhook(user)
		if hook_response.status_code != 200:
			print("Webhook registration error {}".format(hook_response.status_code))
			print(hook_response.text)
			return HttpResponse("Got {} from 3icecream webhook registration; can't proceed.  3icecream error follows.<hr />{}".format(hook_response.status_code, hook_response.text))
		user.webhooked = True
		user.save()

	return render(request, 'scorebrowser/loggedin.html')

def register_webhook(user):
	webhook_url = 'https://3icecream.com/oauth/add_webhook_relationship'
	print("Making webhook request to {}".format(webhook_url))
	print("client_id: [redacted]")
	print("client_secret: [redacted]")
	print("webhook_id: {}".format(settings.WEBHOOK_ID))
	print("access_token: {}".format(user.access_token))

	return requests.post(webhook_url, data={
		'client_id': settings.CLIENT_ID,
		'client_secret': settings.CLIENT_SECRET,
		'webhook_id': settings.WEBHOOK_ID,
		'access_token': user.access_token,
	})

@login_required(login_url='login')
def update_email_form(request):
	if request.method == 'POST':
		form = UpdateEmailForm(request.POST, instance=request.user)
		if form.is_valid():
			django_user = form.save()
			if activate_email(request, django_user, form.cleaned_data.get('email')):
				return render(request, 'scorebrowser/check_your_email.html', {'message_type': 'a confirmation message'})
			else:
				return render(request, 'scorebrowser/update_email.html', {
					'form': UpdateEmailForm(),
					'message': "Couldn't send email -- make sure you typed your email correctly."
				})

	return render(request, 'scorebrowser/update_email.html', {'form': UpdateEmailForm()})

@login_required(login_url='login')
def update_password(request):
	django_user = request.user
	if request.method == 'POST':
		form = SetPasswordForm(django_user, request.POST)
		if form.is_valid():
			form.save()
			return redirect('login')

	return render(request, 'scorebrowser/set_password.html', {'form': SetPasswordForm(django_user)})

def reset_password(request):
	if request.method == 'POST':
		form = PasswordResetForm(request.POST)
		if form.is_valid():
			user_email = form.cleaned_data.get('email')
			django_user = DjangoUser.objects.filter(email=user_email).first()
			if django_user:
				message = render_to_string('scorebrowser/reset_password_email.html', {
					'username': django_user.username,
					'domain': get_current_site(request).domain,
					'uid': urlsafe_base64_encode(force_bytes(django_user.pk)),
					'token': ACCOUNT_ACTIVATION_TOKEN_GENERATOR.make_token(django_user),
					'protocol': 'https' if request.is_secure() else 'http',
				})

				email = EmailMessage('Reset your PPR X password', message, to=[user_email])
				if email.send():
					return render(request, 'scorebrowser/check_your_email.html', {'message_type': 'a password reset link'})

	print("reset_password: Generating reset form")
	newResetForm = PasswordResetForm()
	print("reset_password: Rendering reset template")
	try:
		return render(request, "scorebrowser/reset_password.html", {'form': newResetForm})
	except Exception:
		print("----------")
		traceback.print_exc()
		print("----------")

def finish_reset(request, uidb64, token):
	try:
		uid = force_str(urlsafe_base64_decode(uidb64))
		print("finish_reset: uid {}".format(uid))
		django_user = DjangoUser.objects.get(pk=uid)
		print("finish_reset: username {}".format(django_user.username))

		if ACCOUNT_ACTIVATION_TOKEN_GENERATOR.check_token(django_user, token):
			print("finish_reset: token valid")
			if request.method == 'POST':
				print("finish_reset: POST")
				form = SetPasswordForm(django_user, request.POST)
				if form.is_valid():
					print("finish_reset: form valid")
					form.save()
					print("finish_reset: saved")
					return redirect('login')

			print("finish_reset: GET (or invalid POST)")
			form = SetPasswordForm(django_user)
			return render(request, 'scorebrowser/set_password.html', {'form': form})
		else:
			return render(request, 'scorebrowser/activation_error.html', {
				'error_message': 'That reset link has been used already.'
			})

	except:
		return redirect("/")


@login_required(login_url='login')
def landing(request):
	return render(request, 'scorebrowser/loggedin.html')

def logout_user(request):
	logout(request)
	return redirect('login')

def get_user(request):
	if not request.user or not request.user.is_authenticated:
		return None
	users = User.objects.filter(django_user=request.user)
	if not users:
		return None
	if users[0].reauth:
		return None
	return users[0]

def set_profile_visibility(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	selected_visibility_id = int(request.POST['visibility'])
	user.visibility_id = selected_visibility_id
	user.vis_asked = True
	user.save()
	return HttpResponse(ProfileVisibility.objects.get(id=selected_visibility_id).description)

def set_region(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	selected_region_id = int(request.POST['region'])
	user.region_id = selected_region_id
	user.save()
	return HttpResponse("Updated region.")

def set_romanized_titles(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	posted_value = request.POST.get("pref_value", False)
	# this is not as insane as it looks, because htmx gives us "on" or False.
	user.romanized_titles = True if posted_value else False
	user.save()
	return HttpResponse("Romanized titles " + ("on" if posted_value else "off"))

def update_unlock(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	task_id = int(request.POST['taskId'])
	posted_value = request.POST.get("pref_value", None)
	if (posted_value):
		UserUnlock.objects.create(user=user, task_id=task_id)
	else:
		UserUnlock.objects.filter(user=user, task_id=task_id).delete()
	return HttpResponse("Updated unlock status.")

def update_progressive_unlock(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	task_id = int(request.POST['taskId'])
	event_id = int(request.POST['eventId'])

	UserProgressiveUnlock.objects.filter(user=user, event_id=event_id).delete()
	if task_id != -1:
		UserProgressiveUnlock.objects.create(user=user, event_id=event_id, task_id=task_id).create()

	return HttpResponse("Updated progressive unlock status.")

def update_unlock_event(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	
	request_body = json.loads(request.body)
	event_id = request_body['event_id']
	unlock = request_body['unlock']

	user_unlocks = UserUnlock.objects.filter(user=user, task__event__id=event_id)
	if (unlock):
		already_unlocked = [u.task_id for u in user_unlocks]
		tasks = UnlockTask.objects.filter(event_id=event_id)
		for task in tasks:
			if task.id in already_unlocked:
				continue
			UserUnlock.objects.create(user=user, task=task)
	else:
		user_unlocks.delete()
	return HttpResponse("Updated unlock status.")


@login_required(login_url='login')
def unlocks(request):
	user = get_user(request)
	if not user:
		return redirect('link_sanbai')

	if not request.user.email:
		return redirect('update_email')

	allGroups = UnlockGroup.objects.all().order_by('ordering')
	allEvents = UnlockEvent.objects.filter(group__isnull=False).select_related('version').order_by('ordering')
	allTasks = UnlockTask.objects.all().order_by('ordering')
	allUserUnlocks = UserUnlock.objects.filter(user=user)
	groups = {x.id: x.name for x in allGroups}
	versions = {}
	events = {}
	tasks = {}
	userUnlocks = []
	for event in allEvents:
		versions[event.version_id] = event.version.name
		if event.version_id not in events:
			events[event.version_id] = {}
		if event.group_id not in events[event.version_id]:
			events[event.version_id][event.group_id] = []
		events[event.version_id][event.group_id].append(event)
		eventTasks = [t for t in allTasks if t.event_id == event.id]
		tasks[event.id] = eventTasks
		for task in eventTasks:
			if any(u.task_id == task.id for u in allUserUnlocks):
				userUnlocks.append(task.id)

	progressive_tasks = [u.task_id for u in UserProgressiveUnlock.objects.filter(user=user)]
	userUnlocks.extend(progressive_tasks)

	ordered_events = OrderedDict()
	for version_id in versions:
		version_events = OrderedDict()
		for group in allGroups:
			if group.id in events[version_id]:
				version_events[group.id] = events[version_id][group.id]
		ordered_events[version_id] = version_events

	unlockData = {
		'versions': versions.items(),
		'groups': groups,
		'events': ordered_events,
		'tasks': tasks,
		'userUnlocks': userUnlocks,
		'selectedVisibilityId': user.visibility_id,
		'visibilities': ProfileVisibility.objects.all().order_by('id'),
		'selectedRegionId': user.region_id,
		'regions': Region.objects.all().order_by('id'),
		'romanized_titles': user.romanized_titles,
	}
	return render(request, 'scorebrowser/unlocks.html', unlockData)

def compute_goal(target_quality, chart):
	quality_breakpoints = json.loads(chart.quality_breakpoints)
	if (target_quality < quality_breakpoints[0]):
		return None
	if (target_quality > quality_breakpoints[-1]):
		return 1000000

	normalized_goal = interp(
		target_quality,
		quality_breakpoints,
		json.loads(chart.normscore_breakpoints),
	)
	return (int(-(2**(-normalized_goal))/10)*10) + 1000000

def set_goal(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	user.goal_score = requestBody['target_score']
	user.goal_chart_id = requestBody['chart_id']
	user.save()

	target_quality = interp(
		-math.log2(1000000 - user.goal_score) if user.goal_score < 999999 else -2.323,
		json.loads(user.goal_chart.normscore_breakpoints),
		json.loads(user.goal_chart.quality_breakpoints),
	)
	response = {chart.id: compute_goal(target_quality, chart) for chart in Chart.objects.exclude(quality_breakpoints='')}
	return JsonResponse(response)

def set_chart_notes(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	chart_id = requestBody["chart_id"]
	notes = requestBody["notes"]

	UserChartAux.objects.update_or_create(
		user_id=user.id,
		chart_id=chart_id,
		defaults={'notes': notes},
	)

	return HttpResponse('Set chart notes.')

def set_chart_bookmark(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	chart_id = requestBody["chart_id"]
	bookmark = requestBody["bookmark"]
	UserChartAux.objects.update_or_create(
		user_id=user.id,
		chart_id=chart_id,
		defaults={'bookmark': bookmark},
	)

	return HttpResponse('Set/cleared chart bookmark.')

def set_chart_life4(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	chart_id = requestBody["chart_id"]
	life4_clear = requestBody["life4"]
	UserChartAux.objects.update_or_create(
		user_id=user.id,
		chart_id=chart_id,
		defaults={'life4_clear': life4_clear},
	)

	return HttpResponse('Set/cleared life4 clear.')	


def mark_score_oops(request):
	if request.method != 'POST':
		return HttpResponse(status=405)

	if not request.user.is_authenticated:
		return HttpResponseForbidden("You don't have permission to modify this score.")

	user = get_user(request)
	if user is None:
		return HttpResponseForbidden("You don't have permission to modify this score.")

	request_body = json.loads(request.body)
	target_user_id = request_body.get("user_id")
	if target_user_id is not None and int(target_user_id) != user.id:
		return HttpResponseForbidden("You don't have permission to modify this score.")

	chart_id = request_body["chart_id"]

	with transaction.atomic():
		current_score = (
			UserScore.objects.select_for_update()
			.filter(user=user, chart_id=chart_id, current=True)
			.first()
		)
		if current_score is None:
			return JsonResponse({"error": "No current score found."}, status=404)

		current_score.oops = True
		current_score.current = None
		current_score.save(update_fields=["oops", "current"])

		prior_score = (
			UserScore.objects.select_for_update()
			.filter(user=user, chart_id=chart_id, oops=False)
			.order_by("-timestamp", "-id")
			.first()
		)
		if prior_score is not None:
			prior_score.current = True
			prior_score.save(update_fields=["current"])

	if prior_score is not None:
		clear_type = prior_score.clear_type
		if clear_type == 1:
			aux_entry = UserChartAux.objects.filter(user=user, chart_id=chart_id).first()
			if aux_entry is not None and aux_entry.life4_clear:
				clear_type = 2
		return JsonResponse({
			"score": prior_score.score,
			"clear_type": clear_type,
			"quality": prior_score.quality,
			"flare_gauge": prior_score.flare_gauge,
			"timestamp": prior_score.timestamp,
		})

	return JsonResponse({
		"score": 0,
		"clear_type": 0,
		"quality": None,
		"flare_gauge": None,
		"timestamp": 0,
	})


def _chart_song_title(song, romanized_titles):
	if romanized_titles and song.romanized_title:
		return song.romanized_title
	return song.title


def _query_oops_candidates(user, query, filter_mode):
	base_qs = (
		UserScore.objects.filter(user=user, current=True, oops=False)
		.order_by("-timestamp", "-id")
		.values_list(
			"chart_id",
			"score",
			"timestamp",
			"chart__rating",
			"chart__rerate",
			"chart__difficulty__name",
			"chart__song__title",
			"chart__song__romanized_title",
			"chart__song__searchable_title",
			"chart__song__alternate_title",
		)
	)
	if query:
		terms = query.casefold().split()
		candidates = []
		for row in base_qs.iterator(chunk_size=1000):
			haystack = "\n".join(row[6:10]).casefold()
			if all(term in haystack for term in terms):
				candidates.append(row)
				if len(candidates) >= 50:
					break
	else:
		limit = 100 if filter_mode == "all" else 25
		candidates = list(base_qs[:limit])

	chart_ids = [row[0] for row in candidates]
	prior_by_chart = {}
	if chart_ids:
		for prior in (
			UserScore.objects.filter(
				user=user,
				chart_id__in=chart_ids,
				oops=False,
				current__isnull=True,
			)
			.order_by("chart_id", "-timestamp", "-id")
		):
			if prior.chart_id not in prior_by_chart:
				prior_by_chart[prior.chart_id] = prior.score

	return [
		{
			"chart_id": chart_id,
			"song_title": romanized_title if (user.romanized_titles and romanized_title) else title,
			"difficulty": difficulty_name,
			"rating": rerate if rerate is not None else rating,
			"score": score,
			"timestamp": timestamp,
			"prior_score": prior_by_chart.get(chart_id),
		}
		for (
			chart_id,
			score,
			timestamp,
			rating,
			rerate,
			difficulty_name,
			title,
			romanized_title,
			_searchable_title,
			_alternate_title,
		) in candidates
	]


def _serialize_oops_history(user, limit=50):
	oopsed = (
		UserScore.objects.filter(user=user, oops=True)
		.select_related("chart__song", "chart__difficulty")
		.order_by("-timestamp", "-id")[:limit]
	)
	return [
		{
			"chart_id": s.chart_id,
			"song_title": _chart_song_title(s.chart.song, user.romanized_titles),
			"difficulty": s.chart.difficulty.name,
			"rating": s.chart.rerate if s.chart.rerate is not None else s.chart.rating,
			"score": s.score,
			"timestamp": s.timestamp,
		}
		for s in oopsed
	]


@login_required(login_url='login')
def oops_scores(request):
	user = get_user(request)
	if not user:
		return redirect('link_sanbai')

	if not request.user.email:
		return redirect('update_email')

	return render(request, 'scorebrowser/oops.html', {
		'initial_candidates': _query_oops_candidates(user, '', 'recent'),
		'oops_history': _serialize_oops_history(user),
	})


def oops_search(request):
	if not request.user.is_authenticated:
		return HttpResponseForbidden("You don't have permission to view these scores.")

	user = get_user(request)
	if user is None:
		return HttpResponseForbidden("You don't have permission to view these scores.")

	query = request.GET.get('q', '').strip()
	filter_mode = request.GET.get('filter', 'recent')
	return JsonResponse({
		"scores": _query_oops_candidates(user, query, filter_mode),
	})

def set_selected_rank(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	user.selected_rank = requestBody["rank"]
	user.save()

	return HttpResponse('Set selected rank.')

def set_selected_flare(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	user.selected_flare = requestBody["flare"]
	user.save()

	return HttpResponse('Set selected flare rank.')

def set_trials(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	
	passed = requestBody["passed"]
	count = requestBody["count"]
	rank = requestBody["rank"]

	if passed:
		user.best_trial = max(user.best_trial, rank)
		if count > 1:
			user.second_best_trial = max(user.second_best_trial, rank)
	else:
		user.second_best_trial = min(user.second_best_trial, rank - 1)
		if count == 1:
			user.best_trial = min(user.best_trial, rank - 1)
	user.save()

	return JsonResponse({'best': user.best_trial, 'second': user.second_best_trial})

def set_calories(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)
	
	calories = requestBody["calories"]
	passed = requestBody["passed"]

	if passed:
		user.best_calorie_burn = max(user.best_calorie_burn, calories)
	else:
		user.best_calorie_burn = min(user.best_calorie_burn, calories - 1)
	user.save()

	return JsonResponse({"calories": user.best_calorie_burn})

def set_consecutives(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)

	passed = requestBody["passed"]
	count = requestBody["count"]
	level = requestBody["level"]

	if passed:
		user.best_two_consecutive = max(user.best_two_consecutive, level)
		if count > 2:
			user.best_three_consecutive = max(user.best_three_consecutive, level)
	else:
		user.best_three_consecutive = min(user.best_three_consecutive, level - 1)
		if count == 2:
			user.best_two_consecutive = min(user.best_two_consecutive, level - 1)
	user.save()

	return JsonResponse({2: user.best_two_consecutive, 3: user.best_three_consecutive})

def target_requirement(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)

	goal_id = requestBody["goal_id"]
	version_id = requestBody["version_id"]
	return JsonResponse({'targets': user_targets(user, version_id, add=goal_id)})

def untarget_requirement(request):
	if request.method != 'POST':
		return

	user = get_user(request)
	requestBody = json.loads(request.body)

	goal_id = requestBody["goal_id"]
	version_id = requestBody["version_id"]
	return JsonResponse({'targets': user_targets(user, version_id, remove=goal_id)})

def user_targets(user, version_id, add = None, remove = None):
	current_explicit = set(t.goal_id for t in UserRequirementTarget.objects.filter(user=user, version_id=version_id))
	implications = settings.IMPLICATIONS if version_id > 18 else settings.IMPLICATIONS_A20PLUS

	all_targets = current_explicit.copy()
	if add:
		all_targets.add(add)

	implicit_targets = set()
	for goal_id in all_targets:
		implicit_targets.update(implications[goal_id])
	all_targets.update(implicit_targets)

	if remove:
		if remove in all_targets:
			all_targets.remove(remove)
		removals = set()
		for goal_id in all_targets:
			if remove in implications[goal_id]:
				removals.add(goal_id)
		all_targets -= removals

	implicit_targets = set()
	for goal_id in all_targets:
		implicit_targets.update(implications[goal_id])
	new_explicit = all_targets - implicit_targets

	UserRequirementTarget.objects.filter(user=user, version_id=version_id, goal_id__in=(current_explicit - new_explicit)).delete()
	for goal_id in new_explicit - current_explicit:
		UserRequirementTarget.objects.create(user=user, version_id=version_id, goal_id=goal_id)

	return list(all_targets)

def _synchronization_response(result):
	if result.outcome == SynchronizationOutcome.SYNCHRONIZED:
		return HttpResponse("Synchronized scores.")
	if result.outcome == SynchronizationOutcome.ALREADY_RUNNING:
		return HttpResponse("Synchronization already in progress.")
	if result.outcome == SynchronizationOutcome.REAUTH_REQUIRED:
		return HttpResponse('Need to re-link 3icecream!  Click "Browse Scores" above to do so.')
	if result.outcome == SynchronizationOutcome.UPSTREAM_ERROR:
		return HttpResponse(
			"Got {} from 3icecream; can't proceed.  3icecream error follows.<hr />{}".format(
				result.status_code,
				result.error_body,
			)
		)
	raise ValueError(f"Unexpected synchronization outcome: {result.outcome}")

# This view is called by the 3icecream on-update webhook
# see https://3icecream.com/dev/docs for full details
@csrf_exempt
def synchronization_webhook(request):
	print("Webhook: enter")
	body = request.body.decode('utf-8')
	print("Webhook: decoded body")
	player_id = None
	for component in body.split('&'):
		[key, value] = component.split('=')
		if key == 'player_id':
			player_id = value
			break
	print("Webhook: Got player_id = {}".format(player_id))
	user = User.objects.get(player_id=player_id)
	print("Webhook: Got user, username = {}".format(user.django_user.username))

	if user.last_fetch and ((timezone.now() - user.last_fetch).total_seconds() < 600):
		print("Webhook: Bailing on fetch due to webhook spam for this user.")
		return HttpResponse("Bailing on fetch due to webhook spam.")
	user.last_fetch = timezone.now()
	user.save()
	print("Webhook: Set last fetch time to now")
	return _synchronization_response(synchronize(user))

# This is for players for whom the webhook wasn't called for some reason
def force_synchronization(request):
	user = get_user(request)
	return _synchronization_response(synchronize(user))


def check_locks(song_id, song_locks, cabinet):
	if song_id in song_locks:
		for lock in song_locks[song_id]:
			version_match = (lock.version_id is None) or (lock.version_id == cabinet.version_id)
			region_match = (lock.region_id is None) or (lock.region_id == cabinet.region_id)
			model_match = (lock.model_id is None) or (lock.model_id == cabinet.model_id)
			if version_match and region_match and model_match:
				return True
	return False

@login_required(login_url='login')
def my_scores(request):
	user = get_user(request)
	if not user:
		return redirect('link_sanbai')
	return redirect('scores/{}'.format(user.id))


def forbidden(request):
	return HttpResponse("You don't have permission to view this page.", status=403)


def admin(request):
	if not _is_staff(request):
		return redirect('forbidden')

	visible_users = User.objects.exclude(visibility_id=0)
	user_ids = {u.django_user.username: u.id for u in visible_users}
	return render(request, 'scorebrowser/admin.html', {
		'usernames': sorted(list(user_ids.keys()), key=lambda x: x.lower()),
		'user_ids': user_ids,
	})

UNLOCK_GROUP_ADMIN_CONFIG = {
	'Golden League': {
		'newEvents': [],
		'newTasks': [],
		'specialLinks': [{'text': 'Manage Golden League', 'endpoint': 'manage_golden_league'}],
	},
	'Grand Prix advance play': {
		'newEvents': [],
		'newTasks': [{'text': 'Add GP pack', 'endpoint': 'add_gp_pack'}],
		'specialLinks': [],
	},
	'Extra Savior': {
		'newEvents': [{'text': 'Add Extra Savior folder', 'endpoint': 'add_extra_savior'}],
		'newTasks': [],
		'specialLinks': [],
	},
	'Time-limited events': {
		'newEvents': [
			{'text': 'Add event', 'endpoint': 'add_event'},
			{'text': 'Add GALAXY BRAVE', 'endpoint': 'add_galaxy_brave'},
		],
		'newTasks': [{'text': 'Add task', 'endpoint': 'add_task'}],
		'specialLinks': [],
	},
}
DEFAULT_UNLOCK_GROUP_ADMIN_CONFIG = {
	'newEvents': [],
	'newTasks': [],
	'specialLinks': [],
}


def get_hidden_chart_grid():
	# {title: [chart_id or False for each difficulty, title]}
	hidden_charts = {}
	for chart in Chart.objects.filter(hidden=True).select_related('song'):
		if chart.song.title not in hidden_charts:
			hidden_charts[chart.song.title] = [False, False, False, False, False, chart.song.title]
		hidden_charts[chart.song.title][chart.difficulty_id] = chart.id
	return [v for _, v in sorted(hidden_charts.items(), key=lambda item: item[0].lower())]


VISIBLE_CHART_SEARCH_LIMIT = 25


def search_visible_charts(request):
	"""Return non-hidden charts grouped by song for staff song-title search."""
	if not _is_staff(request):
		return HttpResponseForbidden('Forbidden')

	query = request.GET.get('q', '').strip()
	if not query:
		return JsonResponse({'songs': [], 'truncated': False})

	terms = query.casefold().split()
	songs_by_id = {}
	rejected_song_ids = set()
	rows = Chart.objects.filter(hidden=False).values_list(
		'id',
		'difficulty_id',
		'song_id',
		'song__title',
		'song__romanized_title',
		'song__searchable_title',
		'song__alternate_title',
	)
	for chart_id, difficulty_id, song_id, title, romanized_title, searchable_title, alternate_title in rows:
		if song_id in rejected_song_ids:
			continue
		entry = songs_by_id.get(song_id)
		if entry is None:
			haystack = '\n'.join((title, romanized_title, searchable_title, alternate_title)).casefold()
			if not all(term in haystack for term in terms):
				rejected_song_ids.add(song_id)
				continue
			entry = {
				'song_id': song_id,
				'title': title,
				'charts': [None, None, None, None, None],
			}
			songs_by_id[song_id] = entry
		if 0 <= difficulty_id < 5:
			entry['charts'][difficulty_id] = chart_id

	matched = sorted(songs_by_id.values(), key=lambda item: item['title'].lower())
	truncated = len(matched) > VISIBLE_CHART_SEARCH_LIMIT
	return JsonResponse({'songs': matched[:VISIBLE_CHART_SEARCH_LIMIT], 'truncated': truncated})


def manage_unlocks(request):
	if not _is_staff(request):
		return redirect('forbidden')

	groups = UnlockGroup.objects.order_by('ordering')
	events = list(
		UnlockEvent.objects.filter(version_id=get_current_version_id())
		.select_related('group')
		.annotate(task_count=Count('unlocktask'))
		.order_by('group__ordering', 'ordering')
	)

	group_actions = []
	gp_pack_actions = []
	task_events = []
	special_links = []
	for group in groups:
		config = UNLOCK_GROUP_ADMIN_CONFIG.get(group.name, DEFAULT_UNLOCK_GROUP_ADMIN_CONFIG)
		for spec in config['newEvents']:
			group_actions.append({
				'text': spec['text'],
				'url': reverse(spec['endpoint'], args=[group.id]),
			})
		group_events = [e for e in events if e.group_id == group.id]
		for event in group_events:
			for spec in config['newTasks']:
				if spec['endpoint'] == 'add_gp_pack':
					gp_pack_actions.append({
						'text': spec['text'],
						'event_name': event.name,
						'url': reverse(spec['endpoint'], args=[event.id]),
					})
				elif spec['endpoint'] == 'add_task':
					task_events.append(event)
			for spec in config['specialLinks']:
				special_links.append({
					'text': spec['text'],
					'event_name': event.name,
					'url': reverse(spec['endpoint'], args=[event.id]),
				})

	return render(request, 'scorebrowser/manage_unlocks.html', {
		'eligibleCharts': get_hidden_chart_grid(),
		'groupActions': group_actions,
		'gpPackActions': gp_pack_actions,
		'taskEvents': task_events,
		'specialLinks': special_links,
		'events': events,
	})


def get_hidden_songs():
	hiddenCharts = Chart.objects.filter(hidden=True).select_related('song')
	hiddenSongs = set(chart.song for chart in hiddenCharts)
	return sorted(list(hiddenSongs), key=lambda song: song.title.lower())


def manage_golden_league(request, event_id):
	if not _is_staff(request):
		return redirect('forbidden')

	assembledTasks = []
	previousTask = None
	for task in UnlockTask.objects.filter(event_id=event_id).order_by('ordering'):
		songs = {}  # {title: [unlock ids]}
		for unlock in ChartUnlock.objects.filter(task=task):
			if unlock.chart.song.title not in songs:
				songs[unlock.chart.song.title] = []
			songs[unlock.chart.song.title].append(unlock.id)
		assembledTasks.append({'task': task, 'previousTask': previousTask, 'songs': songs})
		previousTask = task

	return render(request, 'scorebrowser/manage_golden_league.html', {
		'leagueData': assembledTasks,
		'hiddenSongs': get_hidden_songs(),
		'newSongTaskId': previousTask.id,
	})


def move_golden_league_song(request):
	if not _is_staff(request):
		return redirect('forbidden')

	eventId = None
	with transaction.atomic():
		for unlockId in request.POST.getlist('unlockId'):
			unlock = ChartUnlock.objects.get(id=int(unlockId))
			if eventId is None:
				eventId = unlock.task.event.id
			if 'newTaskId' in request.POST:
				unlock.task_id = int(request.POST['newTaskId'])
				unlock.save()
			else:
				unlock.delete()

	return redirect('manage_golden_league/{}'.format(eventId))


def new_golden_league_song(request):
	if not _is_staff(request):
		return redirect('forbidden')

	with transaction.atomic():
		task = UnlockTask.objects.get(id=int(request.POST['taskId']))
		for chart in Chart.objects.filter(song_id=request.POST['song']):
			chart.hidden = False
			chart.save()
			ChartUnlock.objects.create(task_id=task.id, chart=chart)

	return redirect('manage_golden_league/{}'.format(task.event.id))


def _is_staff(request):
	"""Return whether the request is from an authenticated staff user."""
	return request.user.is_authenticated and request.user.is_staff


def _require_staff_post(request):
	"""Enforce POST and staff authentication for unlock-admin mutation endpoints."""
	if request.method != 'POST':
		return HttpResponseNotAllowed(['POST'])
	if not _is_staff(request):
		return HttpResponseForbidden('Forbidden')
	return None


def _rename_unlock_record(request, model_cls, record_id):
	"""Validate and persist a trimmed name for an UnlockEvent or UnlockTask."""
	error_response = _require_staff_post(request)
	if error_response is not None:
		return error_response

	name = request.POST.get('name', '').strip()
	if not name:
		return JsonResponse({'error': 'Name cannot be empty.'}, status=400)

	record = get_object_or_404(model_cls, id=record_id)
	record.name = name
	record.save(update_fields=['name'])
	return JsonResponse({'id': record.id, 'name': record.name})


def _delete_unlock_target(target, chart_unlock_filter, rehide):
	"""Delete an unlock event or task and optionally re-hide orphaned charts."""
	with transaction.atomic():
		affected_chart_ids = []
		if rehide:
			affected_chart_ids = list(
				ChartUnlock.objects.filter(**chart_unlock_filter)
				.values_list('chart_id', flat=True)
				.distinct()
			)
		target.delete()
		if rehide and affected_chart_ids:
			remaining_chart_ids = set(
				ChartUnlock.objects.filter(chart_id__in=affected_chart_ids)
				.values_list('chart_id', flat=True)
			)
			orphaned_chart_ids = [cid for cid in affected_chart_ids if cid not in remaining_chart_ids]
			if orphaned_chart_ids:
				Chart.objects.filter(id__in=orphaned_chart_ids).update(hidden=True)


def manage_unlock_event(request, event_id):
	"""Display and manage tasks belonging to a single UnlockEvent."""
	if not _is_staff(request):
		return redirect('forbidden')

	event = get_object_or_404(UnlockEvent.objects.select_related('group', 'version'), id=event_id)
	tasks = (
		UnlockTask.objects.filter(event=event)
		.order_by('ordering', 'id')
		.prefetch_related('chartunlock_set__chart__song', 'chartunlock_set__chart__difficulty')
	)
	task_rows = []
	for task in tasks:
		charts = [
			f"{cu.chart.song.title} ({cu.chart.difficulty.name} {cu.chart.rating})"
			for cu in task.chartunlock_set.all()
		]
		task_rows.append({'task': task, 'charts': charts})

	return render(request, 'scorebrowser/manage_unlock_event.html', {
		'event': event,
		'taskRows': task_rows,
	})


def rename_unlock_event(request, event_id):
	"""Rename an UnlockEvent via staff-only AJAX POST."""
	return _rename_unlock_record(request, UnlockEvent, event_id)


def rename_unlock_task(request, task_id):
	"""Rename an UnlockTask via staff-only AJAX POST."""
	return _rename_unlock_record(request, UnlockTask, task_id)


def delete_unlock_event(request, event_id):
	"""Delete an UnlockEvent via staff-only POST, optionally re-hiding orphaned charts."""
	error_response = _require_staff_post(request)
	if error_response is not None:
		return error_response

	event = get_object_or_404(UnlockEvent, id=event_id)
	_delete_unlock_target(event, {'task__event_id': event_id}, rehide=bool(request.POST.get('rehide')))
	return redirect('manage_unlocks')


def delete_task(request, task_id):
	"""Delete an UnlockTask via staff-only POST, optionally re-hiding orphaned charts."""
	error_response = _require_staff_post(request)
	if error_response is not None:
		return error_response

	task = get_object_or_404(UnlockTask, id=task_id)
	event_id = task.event_id
	_delete_unlock_target(task, {'task_id': task_id}, rehide=bool(request.POST.get('rehide')))
	return redirect('manage_unlock_event', event_id=event_id)


def unlock_chart_collection(request, pageTitle, namePlaceholder):
	return render(request, 'scorebrowser/unlock_chart_collection.html', {
		'pageTitle': pageTitle,
		'namePlaceholder': namePlaceholder,
		'eligibleCharts': get_hidden_chart_grid(),
	})


def _next_ordering(model_cls):
	return (model_cls.objects.aggregate(Max('ordering'))['ordering__max'] or 0) + 10


def _create_unlock_event(group_id, name, progressive=False):
	return UnlockEvent.objects.create(
		version_id=get_current_version_id(),
		group_id=group_id,
		name=name,
		progressive=progressive,
		ordering=_next_ordering(UnlockEvent),
	)


def create_task(request, event_id):
	with transaction.atomic():
		task = UnlockTask.objects.create(
			event_id=event_id,
			name=request.POST.get('name', '').strip(),
			ordering=_next_ordering(UnlockTask),
		)
		for key in request.POST:
			if not key.isdigit():
				continue
			# no need to check the value;
			# in html forms, the key for a checkbox is absent if it's unchecked.
			
			chart = Chart.objects.get(id=int(key))
			chart.hidden = False
			chart.save()
			ChartUnlock.objects.create(task=task, chart=chart)
	return redirect('manage_unlocks')


def add_gp_pack(request, event_id):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		return create_task(request, event_id)

	return unlock_chart_collection(request, 'New GP pack', 'music pack vol.69')


def add_extra_savior(request, group_id):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		with transaction.atomic():
			event = _create_unlock_event(group_id, request.POST.get('name', '').strip())
			
			allCharts = Chart.objects.all().select_related('song', 'difficulty')
			selectedCharts = {}
			for key in request.POST:
				if not key.isdigit():
					continue

				chart = allCharts.get(id=int(key))
				chart.hidden = False
				chart.save()

				if chart.song.title not in selectedCharts:
					selectedCharts[chart.song.title] = [None, None, None, None, None]
				selectedCharts[chart.song.title][chart.difficulty.id] = chart

			ordering = 0
			for title, charts in sorted(selectedCharts.items(), key=lambda item: item[0].lower()):
				for chart in charts:
					if chart is None:
						continue
					task = UnlockTask.objects.create(
						event=event,
						name='{} ({} {})'.format(title, chart.difficulty.name, chart.rating),
						ordering = ordering
					)
					ordering += 10

					ChartUnlock.objects.create(task=task, chart=chart, extra=True)

		return redirect('manage_unlocks')


	return unlock_chart_collection(request, 'New Extra Savior folder', 'folder name')


def add_galaxy_brave(request, group_id):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		with transaction.atomic():
			event = _create_unlock_event(
				group_id,
				'GALAXY BRAVE: {}'.format(request.POST.get('name', '').upper().strip()),
				progressive=True,
			)
			if 'song' in request.POST:
				charts = Chart.objects.filter(song_id=request.POST['song']).select_related('song', 'difficulty').order_by('difficulty_id')
			else:
				chart_ids = [int(k) for k in request.POST if k.isdigit()]
				charts = Chart.objects.filter(id__in=chart_ids).select_related('song', 'difficulty').order_by('song__title', 'difficulty_id')
			ordering = 0
			for chart in charts:
				task = UnlockTask.objects.create(
					event=event,
					name='{} ({})'.format(chart.song.title, chart.difficulty.name),
					ordering=ordering,
				)
				ordering += 10
				ChartUnlock.objects.create(task=task, chart=chart)
				chart.hidden = False
				chart.save()
		return redirect('manage_unlocks')

	return render(request, 'scorebrowser/add_galaxy_brave.html', {'songs': get_hidden_songs()})


def add_event(request, group_id):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		_create_unlock_event(
			group_id,
			request.POST.get('name', '').strip(),
			progressive='progressive' in request.POST,
		)
		return redirect('manage_unlocks')

	return render(request, 'scorebrowser/add_event.html')


def add_task(request, event_id=None):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		target_event_id = event_id or request.POST.get('event_id')
		return create_task(request, target_event_id)

	if event_id is None:
		return redirect('manage_unlocks')

	event = UnlockEvent.objects.get(id=event_id)
	return unlock_chart_collection(request, 'New {} task'.format(event.name), 'task name')


def default_charts(request):
	if not _is_staff(request):
		return redirect('forbidden')

	if request.method == 'POST':
		allCharts = Chart.objects.all().select_related('song', 'difficulty')
		selectedCharts = {}
		for key in request.POST:
			if not key.isdigit():
				continue

			chart = allCharts.get(id=int(key))
			chart.hidden = False
			chart.save()

		return redirect('manage_unlocks')

	return unlock_chart_collection(request, 'Mark default charts', 'type anything to confirm and hit enter')


@login_required(login_url='login')
def scores(request, user_id):
	#### USER RETRIEVAL ####
	user_id = int(user_id)
	scores_user = User.objects.get(id=user_id)

	logged_in_user = get_user(request)
	if not logged_in_user:
		return redirect('link_sanbai')

	# Decide access before doing any work on the profile owner's behalf, so a
	# forbidden request never registers a webhook or synchronizes their scores.
	if user_id != logged_in_user.id:
		min_visibility = 2
		if logged_in_user.django_user.is_staff:
			min_visibility = 1
		if scores_user.visibility.id < min_visibility:
			return HttpResponseForbidden("You don't have permission to view this page.")

	synchronized = False
	if settings.WEBHOOK_ID and not scores_user.webhooked:
		hook_response = register_webhook(scores_user)
		if hook_response.status_code != 200:
			if not refresh_user(scores_user):
				return redirect('link_sanbai')
			hook_response = register_webhook(scores_user)
			if hook_response.status_code != 200:
				return redirect('link_sanbai')
		scores_user.webhooked = True
		scores_user.save()

		synchronize(scores_user)
		synchronized = True

	#### POST-CREATION EMAIL REGISTRATION ####
	# this is for users that signed up before I introduced email validation.
	if not request.user.email:
		return redirect('update_email')


	#### DB SCORE RETRIEVAL ####

	current_scores = {}
	score_db_query = UserScore.objects.filter(user=scores_user, current=True)
	if (not synchronized) and (len(score_db_query) == 0) and scores_user.access_token:
		synchronize(scores_user)
		score_db_query = UserScore.objects.filter(user=scores_user, current=True)
	for score in score_db_query:
		current_scores[score.chart_id] = score

	#### TARGET QUALITY COMPUTATION ####

	target_quality = None
	if scores_user.goal_chart:
		goal_score = sorted([0, scores_user.goal_score, 1000000])[1]
		normalized = -math.log2(1000000 - goal_score) if goal_score < 999999 else -2.323
		target_quality = interp(
			normalized,
			json.loads(scores_user.goal_chart.normscore_breakpoints),
			json.loads(scores_user.goal_chart.quality_breakpoints),
		)

	#### PER-USER CHART DATA RETRIEVAL ####

	aux = {entry.chart_id: entry for entry in UserChartAux.objects.filter(user_id=scores_user.id)}

	#### UNLOCKS AND REGIONLOCK PROCESSING ####

	VISIBLE = 0
	EXTRA = 1
	LOCKED = 2
	UNAVAILABLE = 3

	song_locks = {}
	for lock in SongLock.objects.all():
		if lock.song_id not in song_locks:
			song_locks[lock.song_id] = []
		song_locks[lock.song_id].append(lock)

	version_names = [{'id': v.id, 'name': v.name} for v in Version.objects.all().order_by('id')]
	cab_names = [
		{'id': 0, 'name': 'White'},
		{'id': 1, 'name': 'Gold'},
		{'id': 2, 'name': 'Gold only'},
	]

	all_cabinets = Cabinet.objects.all()
	[white_cab] = [c for c in all_cabinets if (not c.gold and c.region_id == scores_user.region_id)]
	[gold_cab] = [c for c in all_cabinets if c.gold]
	cabinets = [white_cab, gold_cab]
	cab_versions = set(c.version_id for c in cabinets)

	# {version id: {chart id: [requirements]}}
	chart_unlocks = {v: {} for v in cab_versions}
	for chart_unlock in ChartUnlock.objects.all().select_related("task__event", "task__event__group"):
		version_id = chart_unlock.task.event.version_id
		if version_id not in cab_versions:
			continue
		if chart_unlock.chart_id not in chart_unlocks[version_id]:
			chart_unlocks[version_id][chart_unlock.chart_id] = []
		chart_unlocks[version_id][chart_unlock.chart_id].append(chart_unlock)

	# set of task ids this user has completed
	user_unlocks = set(u.task_id for u in UserUnlock.objects.filter(user=scores_user))

	for u in UserProgressiveUnlock.objects.filter(user=scores_user).select_related("task__event"):
		# this is `set` update, not queryset.update -- just a local variable.
		user_unlocks.update(v.id for v in UnlockTask.objects.filter(event=u.task.event, ordering__lte=u.task.ordering))
	
	#### DATATABLE ENTRY GENERATION ####

	scores_data = []

	# {song_id: [ratings]}
	all_charts = {}
	any_hidden = False

	chart_query = Chart.objects.all().select_related("song", "song__version", "difficulty")
	same_user = (logged_in_user.id == user_id)

	for chart in chart_query:
		entry = {}
		default_chart = True
		amethyst_required = True
		if chart.song.removed:
			default_chart = False
			amethyst_required = False
			entry["0"] = UNAVAILABLE
			entry["1"] = UNAVAILABLE
		elif chart.hidden:
			any_hidden = True
			default_chart = False
			amethyst_required = False
			entry["0"] = VISIBLE
			entry["1"] = VISIBLE
		else:
			for i, cabinet in enumerate(cabinets):
				cab_vis_id = str(i)
				if chart.song.version_id > cabinet.version_id:
					entry[cab_vis_id] = UNAVAILABLE
					default_chart = False
					amethyst_required = False
					continue

				if check_locks(chart.song_id, song_locks, cabinet):
					entry[cab_vis_id] = UNAVAILABLE
					default_chart = False
					amethyst_required = False
					continue
				
				chart_vis = VISIBLE
				if chart.id in chart_unlocks[cabinet.version_id]:
					requirements = chart_unlocks[cabinet.version_id][chart.id]
					for r in requirements:
						default_chart = False
						if not r.task.event.amethyst_required:
							amethyst_required = False
						if (not r.extra) and (not r.task.event.group):
							chart_vis = UNAVAILABLE
							break
						if (r.task_id not in user_unlocks):
							chart_vis = max(chart_vis, (EXTRA if r.extra else LOCKED))
				entry[cab_vis_id] = chart_vis

		if entry["0"] <= entry["1"]:
			entry["2"] = UNAVAILABLE
		else:
			entry["2"] = entry["1"]

		if chart.song_id not in all_charts:
			all_charts[chart.song_id] = [-1, -1, -1, -1, -1]
		chart_rating = chart.rerate or chart.rating
		all_charts[chart.song_id][chart.difficulty_id] = chart_rating

		spice = chart.spice

		if chart.id in current_scores:
			db_score = current_scores[chart.id]
			score = db_score.score
			timestamp = db_score.timestamp
			clearType = db_score.clear_type
			quality = db_score.quality
			flare_gauge = db_score.flare_gauge
		else:
			score = 0
			timestamp = 0
			clearType = 0
			quality = None
			flare_gauge = None

		if (clearType == 1) and (chart.id in aux) and (aux[chart.id].life4_clear):
			clearType = 2

		goal = None
		if (target_quality is not None) and (chart.quality_breakpoints):
			goal = compute_goal(target_quality, chart)

		notes = ''
		bookmarked = False
		if same_user and (chart.id in aux):
			notes = aux[chart.id].notes
			bookmarked = aux[chart.id].bookmark

		entry['game_version'] = { 'id': chart.song.version_id, 'name': chart.song.version.name }
		entry['song_id'] = chart.song_id
		entry['song_name'] = { 'title': chart.song.title, 'sort_key': chart.song.sort_key }
		entry['alternate_title'] = chart.song.alternate_title
		entry['romanized_title'] = chart.song.romanized_title
		entry['searchable_title'] = chart.song.searchable_title
		entry['difficulty'] = { 'id': chart.difficulty_id, 'name': chart.difficulty.name, 'rating': chart_rating }
		entry['rating'] = chart_rating
		entry['spice'] = spice
		entry['score'] = score
		entry['clear_type'] = clearType
		entry['quality'] = quality
		entry['flare_gauge'] = flare_gauge
		entry['goal'] = goal
		entry['spiced'] = spice is not None
		entry['chart_id'] = chart.id
		entry['distance'] = (goal - score) if goal else 0
		entry['timestamp'] = timestamp
		entry['notes'] = notes
		entry['bookmarked'] = bookmarked
		entry['default_chart'] = default_chart
		entry['amethyst_required'] = amethyst_required
		entry['hidden'] = chart.hidden
		entry['removed'] = chart.song.removed
		entry['tracked'] = chart.tracked
		entry['active_requirement'] = False  # i hate doing this but i don't see another way to get datatables.js to actually let me set this column.
		scores_data.append(entry)

	scores_data.sort(key=lambda x: x['quality'] or 0, reverse=True)
	for i, entry in enumerate(scores_data):
		entry['rank'] = i + 1

	life4_reqs = {
		'trials': {'best': scores_user.best_trial, 'second': scores_user.second_best_trial},
		'calories': scores_user.best_calorie_burn,
		'consecutives': {2: scores_user.best_two_consecutive, 3: scores_user.best_three_consecutive},
	}

	requirement_targets = user_targets(scores_user, white_cab.version_id)
	return render(request, 'scorebrowser/scores.html', {
		'scores': json.dumps(scores_data),
		'cabinets': cab_names,
		'versions': version_names,
		'white_version': white_cab.version_id,
		'all_charts': json.dumps(all_charts),
		'romanized_titles': logged_in_user.romanized_titles,
		'life4_reqs': json.dumps(life4_reqs),
		'requirement_targets': json.dumps(requirement_targets),
		'selected_rank': scores_user.selected_rank,
		'selected_flare': scores_user.selected_flare,
		'selected_visibility_id': logged_in_user.visibility_id,
		'visibilities': ProfileVisibility.objects.all().order_by('id'),
		'ask_for_vis': (same_user and not logged_in_user.vis_asked),
		'any_hidden': any_hidden,
		'same_user': same_user,
		'username': scores_user.django_user.username,
		'synchronization_in_progress': is_synchronization_in_progress(scores_user),
	})
