from django.shortcuts import render, redirect
from django.http import JsonResponse, FileResponse, HttpResponseBadRequest
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404
from django.core.files.storage import default_storage
from django.conf import settings
from .models import TagManager, Annotators, Validators

import json
import os
import re
import pandas as pd
import requests
import traceback
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# NER model endpoints
# ---------------------------------------------------------------------------
URL_GEN = "http://127.0.0.1:8002/predict"
URL_GEN_LEARN = "http://127.0.0.1:8002/learn"
URL_FIN = "http://127.0.0.1:8004/predict"
URL_MED = "http://127.0.0.1:8006/predict"

# ---------------------------------------------------------------------------
# Directory helpers
# ---------------------------------------------------------------------------
RESULTS_DIR = os.path.join(settings.BASE_DIR, 'output')

DOMAIN_CONFIG = {
    'Gen': {
        'text_dir':    os.path.join(settings.BASE_DIR, 'tagproject', 'text_files'),
        'picked_json': os.path.join(settings.BASE_DIR, 'tagproject', 'picked_files.json'),
        'results_file': os.path.join(settings.BASE_DIR, 'tagproject', 'results', 'annotations_gen.xlsx'),
        'final_file':  os.path.join(settings.BASE_DIR, 'output', 'final_gen.xlsx'),
        'url':         URL_GEN,
    },
    'Med': {
        'text_dir':    os.path.join(settings.BASE_DIR, 'tagproject', 'text_files_med'),
        'picked_json': os.path.join(settings.BASE_DIR, 'tagproject', 'picked_files_med.json'),
        'results_file': os.path.join(settings.BASE_DIR, 'tagproject', 'results', 'annotations_med.xlsx'),
        'final_file':  os.path.join(settings.BASE_DIR, 'output', 'final_med.xlsx'),
        'url':         URL_MED,
    },
    'Fin': {
        'text_dir':    os.path.join(settings.BASE_DIR, 'tagproject', 'text_files_fin'),
        'picked_json': os.path.join(settings.BASE_DIR, 'tagproject', 'picked_files_fin.json'),
        'results_file': os.path.join(settings.BASE_DIR, 'tagproject', 'results', 'annotations_fin.xlsx'),
        'final_file':  os.path.join(settings.BASE_DIR, 'output', 'final_fin.xlsx'),
        'url':         URL_FIN,
    },
}


def _get_domain_cfg(domain):
    """Return config dict for a domain, defaulting to Gen."""
    return DOMAIN_CONFIG.get(domain, DOMAIN_CONFIG['Gen'])


def _load_picked(picked_json_path):
    """Load picked-files JSON, returning an empty dict if missing/corrupt."""
    if not os.path.exists(picked_json_path):
        return {}
    try:
        with open(picked_json_path, 'r') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_picked(picked_json_path, data):
    os.makedirs(os.path.dirname(picked_json_path), exist_ok=True)
    with open(picked_json_path, 'w') as f:
        json.dump(data, f, indent=2)


def _permanent_picked_files(picked_data):
    """Return set of filenames that were permanently submitted."""
    return {k for k, v in picked_data.items() if v.get('permanent', False)}


def _call_ner(url, content):
    """POST content to NER service, return tag list or [] on failure."""
    try:
        response = requests.post(url, json={"paragraph": content}, timeout=10)
        if response.status_code == 200:
            return response.json()
    except Exception as e:
        print(f"NER call failed: {e}")
    return []


def _next_available_file(text_dir, picked_data, skipped=None):
    """
    Return (filename, content) for the next unprocessed, unskipped file,
    or (None, None) if none remain.

    Only *permanently* submitted files are excluded from the pool.
    Temporarily-picked files (opened but not submitted) are re-eligible.
    """
    skipped = skipped or set()
    permanent = _permanent_picked_files(picked_data)

    all_files = sorted(f for f in os.listdir(text_dir) if f.endswith('.txt'))
    remaining = [f for f in all_files if f not in permanent and f not in skipped]

    if not remaining:
        return None, None

    next_file = remaining[0]
    file_path = os.path.join(text_dir, next_file)
    with open(file_path, 'r', encoding='utf-8') as fh:
        content = fh.read()
    return next_file, content


def _mark_picked_temp(picked_data, filename):
    """Record a file as temporarily picked (opened, not yet submitted)."""
    if filename not in picked_data or not picked_data[filename].get('permanent'):
        picked_data[filename] = {
            'picked_at': datetime.now(timezone.utc).isoformat(),
            'permanent': False,
        }


# ---------------------------------------------------------------------------
# Page views
# ---------------------------------------------------------------------------

@login_required(login_url='')
def home(request):
    tm = TagManager.get_instance()
    return render(request, 'tags/home.html', {
        'tags': tm.tags,
        'tags2': tm.tags_med,
        'tags3': tm.tags_fin,
    })


@login_required(login_url='')
def domain(request):
    return render(request, 'tags/domain.html')


@login_required(login_url='')
def inference(request):
    tm = TagManager.get_instance()
    return render(request, 'tags/inference.html', {
        'tags': tm.tags,
        'tags2': tm.tags_med,
        'tags3': tm.tags_fin,
    })


@staff_member_required
@login_required(login_url='')
def adminhome(request):
    tm = TagManager.get_instance()
    return render(request, 'tags/adminhome.html', {
        'tags': tm.tags,
        'tags2': tm.tags_med,
        'tags3': tm.tags_fin,
    })


@login_required(login_url='')
def selection(request):
    return render(request, 'tags/selection.html')


@login_required(login_url='')
def validation(request):
    return render(request, 'tags/validation_domain.html')


@login_required(login_url='')
def validation_domain(request):
    return render(request, 'tags/validation_domain.html')


@login_required(login_url='')
def validation_home(request):
    domain = request.GET.get('domain', 'Gen')
    tm = TagManager.get_instance()

    tags_map = {
        'Gen': tm.tags,
        'Med': tm.tags_med,
        'Fin': getattr(tm, 'tags_fin', []),
    }
    return render(request, 'tags/validation_home.html', {
        'tags':   tags_map.get(domain, tm.tags),
        'tags2':  tm.tags_med,
        'domain': domain,
    })


def users(request):
    all_users = []
    for a in Annotators.objects.all():
        all_users.append({'username': a.username, 'email': getattr(a, 'email', 'N/A'), 'role': 'Annotator'})
    for v in Validators.objects.all():
        all_users.append({'username': v.username, 'email': '', 'role': 'Validator'})
    return render(request, 'tags/users.html', {'users': all_users})


def tags(request):
    tm = TagManager.get_instance()
    return render(request, 'tags/tagpage.html', {
        'tags':     tm.tags,
        'tags_med': tm.tags_med,
        'tags_fin': tm.tags_fin,
    })


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def login_page(request):
    if request.method == 'POST':
        username  = request.POST.get('username')
        password  = request.POST.get('password')
        task_type = request.POST.get('task_type')

        # Admin shortcut (no task_type required)
        if not task_type:
            user = authenticate(request, username=username, password=password)
            if user and (user.is_staff or user.is_superuser):
                login(request, user)
                return redirect('/adminhome')
            return render(request, 'registration/login.html', {
                'error': 'Please select a task type to continue.'
            })

        if task_type == 'annotation':
            try:
                annotator = Annotators.objects.get(username=username, password=password)
                user = authenticate(request, username=username, password=password)
                if user:
                    login(request, user)
                    request.session['task_type'] = task_type
                    request.session['annotator_id'] = annotator.ID
                    return redirect('/domain')
            except Annotators.DoesNotExist:
                pass
            return render(request, 'registration/login.html', {
                'error': 'Invalid credentials or not authorized for annotation.'
            })

        if task_type == 'validation':
            try:
                validator = Validators.objects.get(username=username, password=password)
                user = authenticate(request, username=username, password=password)
                if user:
                    login(request, user)
                    request.session['task_type'] = task_type
                    request.session['validator_id'] = validator.ID
                    return redirect('/validation')
            except Validators.DoesNotExist:
                pass
            return render(request, 'registration/login.html', {
                'error': 'Invalid credentials or not authorized for validation.'
            })

    return render(request, 'registration/login.html')


def logout_view(request):
    logout(request)
    return redirect('/')


# ---------------------------------------------------------------------------
# Tag management
# ---------------------------------------------------------------------------

@csrf_exempt
def add_tag(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})

    data     = json.loads(request.body.decode('utf-8'))
    new_tag  = data.get('tag', '').strip()
    category = data.get('category', 'Gen')
    tm       = TagManager.get_instance()

    category_map = {
        'Gen': ('tags',     tm.tags),
        'Med': ('tags_med', tm.tags_med),
        'Fin': ('tags_fin', tm.tags_fin),
    }

    if category not in category_map:
        return JsonResponse({'status': 'error', 'message': 'Unknown category'})

    attr, tag_list = category_map[category]
    if not new_tag or new_tag in tag_list:
        return JsonResponse({'status': 'error', 'message': 'Tag empty or already exists'})

    tag_list.append(new_tag)
    tm.save()
    return JsonResponse({'status': 'success', 'tags': tag_list})


@csrf_exempt
def clear_tags(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        tm = TagManager.get_instance()
        tm.tags     = []
        tm.tags_med = []
        tm.save()
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


@csrf_exempt
def delete_tag(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        tag_to_delete = request.POST.get('tag', '').strip()
        if not tag_to_delete:
            return JsonResponse({'status': 'error', 'message': 'No tag specified.'})
        tm = TagManager.get_instance()
        if tag_to_delete in tm.tags:
            tm.tags.remove(tag_to_delete)
            tm.save()
            return JsonResponse({'status': 'success'})
        return JsonResponse({'status': 'error', 'message': 'Tag not found.'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


# ---------------------------------------------------------------------------
# Annotator / Validator management
# ---------------------------------------------------------------------------

@csrf_exempt
def add_annotator(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        data     = json.loads(request.body)
        username = data.get('username', '').strip()
        password = data.get('password', '')

        if not username or not password:
            return JsonResponse({'status': 'error', 'message': 'Username and password are required'})
        if Annotators.objects.filter(username=username).exists():
            return JsonResponse({'status': 'error', 'message': 'Username already exists'})

        next_id = (Annotators.objects.order_by('-ID').first().ID + 1) if Annotators.objects.exists() else 1
        User.objects.create_user(username=username, email=username, password=password)
        Annotators.objects.create(ID=next_id, username=username, password=password)

        return JsonResponse({'status': 'success', 'data': {'id': next_id, 'username': username}})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


@csrf_exempt
def add_validator(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        data     = json.loads(request.body)
        username = data.get('username', '').strip()
        password = data.get('password', '')

        if not username or not password:
            return JsonResponse({'status': 'error', 'message': 'Username and password are required'})
        if Validators.objects.filter(username=username).exists() or User.objects.filter(username=username).exists():
            return JsonResponse({'status': 'error', 'message': 'Username already exists'})

        next_id = (Validators.objects.order_by('-ID').first().ID + 1) if Validators.objects.exists() else 1
        User.objects.create_user(username=username, password=password)
        Validators.objects.create(ID=next_id, username=username, password=password)

        return JsonResponse({'status': 'success', 'data': {'id': next_id, 'username': username}})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


@csrf_exempt
def remove_annotator(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        username = json.loads(request.body).get('username', '').strip()
        if not username:
            return JsonResponse({'status': 'error', 'message': 'Username required'})

        annotator = Annotators.objects.filter(username=username).first()
        if not annotator:
            return JsonResponse({'status': 'error', 'message': 'Annotator not found'})
        annotator.delete()

        user = User.objects.filter(username=username).first()
        if user:
            user.delete()

        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


@csrf_exempt
def remove_validator(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    try:
        username = json.loads(request.body).get('username', '').strip()
        if not username:
            return JsonResponse({'status': 'error', 'message': 'Username required'})

        validator = Validators.objects.filter(username=username).first()
        if not validator:
            return JsonResponse({'status': 'error', 'message': 'Validator not found'})
        validator.delete()

        user = User.objects.filter(username=username).first()
        if user:
            user.delete()

        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


# ---------------------------------------------------------------------------
# File upload
# ---------------------------------------------------------------------------

@csrf_exempt
def upload_file(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'}, status=400)

    uploaded_file = request.FILES.get('file')
    if not uploaded_file:
        return JsonResponse({'status': 'error', 'message': 'No file provided'}, status=400)
    if not uploaded_file.name.endswith('.txt'):
        return JsonResponse({'status': 'error', 'message': 'Only .txt files are accepted'}, status=400)

    category   = request.POST.get('category', 'text_files')
    upload_dir = os.path.join(settings.BASE_DIR, 'tagproject', category)
    os.makedirs(upload_dir, exist_ok=True)

    file_path = os.path.join(upload_dir, uploaded_file.name)
    with default_storage.open(file_path, 'wb+') as dest:
        for chunk in uploaded_file.chunks():
            dest.write(chunk)

    return JsonResponse({'status': 'success', 'message': 'File uploaded successfully'})


# ---------------------------------------------------------------------------
# Annotation: get paragraph
# ---------------------------------------------------------------------------

def get_paragraph(request):
    domain = request.GET.get('selectedDomain', 'Gen')
    cfg    = _get_domain_cfg(domain)

    text_dir     = cfg['text_dir']
    picked_path  = cfg['picked_json']
    ner_url      = cfg['url']

    if not os.path.isdir(text_dir):
        return JsonResponse({'status': 'error', 'message': f'Text directory not found: {text_dir}'})

    picked_data = _load_picked(picked_path)

    next_file, content = _next_available_file(text_dir, picked_data)
    if next_file is None:
        return JsonResponse({'status': 'error', 'message': 'No text files available. All have been annotated.'})

    # Mark as temporarily picked so two users don't get the same file simultaneously
    _mark_picked_temp(picked_data, next_file)
    _save_picked(picked_path, picked_data)

    taglist = _call_ner(ner_url, content)

    return JsonResponse({
        'status':    'success',
        'paragraph': content,
        'filename':  next_file,
        'taglist':   taglist,
    })


# ---------------------------------------------------------------------------
# Annotation: skip file
# ---------------------------------------------------------------------------

def skip_file(request):
    domain       = request.GET.get('selectedDomain', 'Gen')
    current_file = request.GET.get('currentFileName', '')
    cfg          = _get_domain_cfg(domain)

    text_dir    = cfg['text_dir']
    picked_path = cfg['picked_json']
    ner_url     = cfg['url']

    # Session-based skip list
    if 'skipped_files' not in request.session:
        request.session['skipped_files'] = []

    picked_data = _load_picked(picked_path)

    # Remove the current file from picked so it can be re-assigned later
    if current_file and current_file in picked_data and not picked_data[current_file].get('permanent'):
        del picked_data[current_file]

    # Add to session skip list
    if current_file and current_file not in request.session['skipped_files']:
        request.session['skipped_files'].append(current_file)
        request.session.modified = True

    skipped = set(request.session['skipped_files'])
    next_file, content = _next_available_file(text_dir, picked_data, skipped=skipped)

    if next_file is None:
        # All files either submitted or skipped — reset skip list and try again
        request.session['skipped_files'] = []
        request.session.modified = True
        next_file, content = _next_available_file(text_dir, picked_data)
        if next_file is None:
            return JsonResponse({'status': 'error', 'message': 'No more files available.'})

    _mark_picked_temp(picked_data, next_file)
    _save_picked(picked_path, picked_data)

    taglist = _call_ner(ner_url, content)

    return JsonResponse({
        'status':    'success',
        'paragraph': content,
        'filename':  next_file,
        'taglist':   taglist,
    })


# ---------------------------------------------------------------------------
# Annotation: submit
# ---------------------------------------------------------------------------

@csrf_exempt
def submit_file(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})

    data        = json.loads(request.body)
    filename    = data.get('filename', 'default.xlsx')
    annotations = data.get('data', [])
    auto_ann    = data.get('autotaglist', [])
    domain      = data.get('domain', 'Gen')
    cfg         = _get_domain_cfg(domain)

    # Count non-O tags
    ct = sum(1 for s in annotations for tag in s.get('annotations', {}).values() if tag != 'O')

    # Update annotator counters
    username  = request.user.username
    annotator = get_object_or_404(Annotators, username=username)
    count_field = {'Gen': 'general_tagged_count', 'Med': 'medical_tagged_count', 'Fin': 'financial_tagged_count'}.get(domain, 'general_tagged_count')

    # Save remaining (unsubmitted) sentences as a text file for re-annotation
    remaining_data = data.get('remainingData', {})
    if remaining_data:
        sentence_list = []
        for sentence_data in remaining_data.values():
            words = [wd['word'] for wd in sentence_data['annotations'].values()]
            sentence_list.append(' '.join(words))
        remaining_text = '.\n'.join(sentence_list)

        remaining_dir = cfg['text_dir']
        os.makedirs(remaining_dir, exist_ok=True)
        remaining_path = os.path.join(remaining_dir, f"{filename}_remaining.txt")
        with open(remaining_path, 'w', encoding='utf-8') as fh:
            fh.write(remaining_text)

        setattr(annotator, count_field, getattr(annotator, count_field) + ct)

    # Append annotations to the domain Excel file
    results_file = cfg['results_file']
    os.makedirs(os.path.dirname(results_file), exist_ok=True)

    records = []
    for sentence in annotations:
        snum = sentence.get('sentence_number', '')
        for word_key, tag in sentence.get('annotations', {}).items():
            records.append({
                'Sentence Number': snum,
                'Word': str(word_key),
                'Tag': str(tag),
            })

    df_new = pd.DataFrame(records)
    if os.path.exists(results_file):
        df_existing = pd.read_excel(results_file)
        df_new = pd.concat([df_existing, df_new], ignore_index=True)
    df_new.to_excel(results_file, index=False)

    # Update tagged count (submission counts regardless of remaining)
    setattr(annotator, count_field, getattr(annotator, count_field) + ct)
    annotator.save()

    # Mark file as permanently submitted in picked_files JSON
    picked_path = cfg['picked_json']
    picked_data = _load_picked(picked_path)
    picked_data[filename] = {
        'picked_at': datetime.now(timezone.utc).isoformat(),
        'permanent': True,
    }
    _save_picked(picked_path, picked_data)

    return JsonResponse({'status': 'success', 'message': f"'{filename}' submitted."})


# ---------------------------------------------------------------------------
# Auto-tag
# ---------------------------------------------------------------------------

@csrf_exempt
def auto_tag(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})

    data   = json.loads(request.body)
    text   = data.get('texttotag', '')
    domain = data.get('selectedDomain', 'Gen')
    taglist = _call_ner(_get_domain_cfg(domain)['url'], text)
    return JsonResponse({'status': 'success', 'paragraph': text, 'taglist': taglist})


# ---------------------------------------------------------------------------
# Heartbeat
# ---------------------------------------------------------------------------

@csrf_exempt
def heartbeat(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error'}, status=400)
    try:
        data         = json.loads(request.body)
        current_file = data.get('current_file', '')
        domain       = data.get('category', 'Gen')

        if not current_file:
            return JsonResponse({'error': 'Missing file name'}, status=400)

        picked_path = _get_domain_cfg(domain)['picked_json']
        picked_data = _load_picked(picked_path)

        if current_file in picked_data:
            picked_data[current_file]['picked_at'] = datetime.now(timezone.utc).isoformat()
            _save_picked(picked_path, picked_data)

        return JsonResponse({'status': 'alive'})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=400)


# ---------------------------------------------------------------------------
# Reset picked files
# ---------------------------------------------------------------------------

def reset_picked_files(request):
    domain      = request.GET.get('domain', 'Gen')
    picked_path = _get_domain_cfg(domain)['picked_json']
    try:
        _save_picked(picked_path, {})
        return JsonResponse({'status': 'success', 'message': 'Picked files reset.'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


# ---------------------------------------------------------------------------
# File listing / download / delete
# ---------------------------------------------------------------------------

def list_result_files(request):
    try:
        files = [f for f in os.listdir(RESULTS_DIR) if f.endswith('.xlsx')]
        return JsonResponse({'files': files})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


def list_uploaded_files(request):
    try:
        return JsonResponse({
            'text_files':     [f for f in os.listdir(DOMAIN_CONFIG['Gen']['text_dir']) if f.endswith('.txt')],
            'text_files_fin': [f for f in os.listdir(DOMAIN_CONFIG['Fin']['text_dir']) if f.endswith('.txt')],
            'text_files_med': [f for f in os.listdir(DOMAIN_CONFIG['Med']['text_dir']) if f.endswith('.txt')],
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)})


def download_result_file(request):
    filename = request.GET.get('filename', '').strip()
    if not filename:
        return HttpResponseBadRequest('Missing filename')
    file_path = os.path.join(RESULTS_DIR, filename)
    if os.path.exists(file_path):
        return FileResponse(open(file_path, 'rb'), as_attachment=True)
    return JsonResponse({'status': 'error', 'message': 'File not found'})


@csrf_exempt
def delete_result_file(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    filename  = json.loads(request.body).get('filename', '').strip()
    file_path = os.path.join(RESULTS_DIR, filename)
    if filename and os.path.exists(file_path):
        os.remove(file_path)
        return JsonResponse({'status': 'success'})
    return JsonResponse({'status': 'error', 'message': 'File not found'})


@csrf_exempt
def delete_upload_file(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})
    data      = json.loads(request.body)
    filename  = data.get('filename', '').strip()
    folder    = data.get('folder', '').strip()
    if not filename or not folder:
        return JsonResponse({'status': 'error', 'message': 'filename and folder are required'})
    file_path = os.path.join(settings.BASE_DIR, 'tagproject', folder, filename)
    if os.path.exists(file_path):
        os.remove(file_path)
        return JsonResponse({'status': 'success'})
    return JsonResponse({'status': 'error', 'message': 'File not found'})


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@login_required(login_url='')
def get_annotations(request):
    domain         = request.GET.get('domain', 'Gen')
    cfg            = _get_domain_cfg(domain)
    processed_file = os.path.join(settings.BASE_DIR, 'tagproject', f'processed_paragraphs_{domain.lower()}.json')

    processed_ids = []
    if os.path.exists(processed_file):
        try:
            with open(processed_file, 'r') as f:
                processed_ids = json.load(f)
        except Exception:
            processed_ids = []

    file_path = cfg['results_file']
    if not os.path.exists(file_path):
        return JsonResponse({'status': 'error', 'message': f'Annotation file not found for {domain} domain'})

    try:
        df = pd.read_excel(file_path)

        # Assign paragraph IDs: increment whenever sentence_number resets to 0
        paragraph_ids  = []
        current_para   = 0
        last_sent_num  = None

        for _, row in df.iterrows():
            snum = int(row['Sentence Number'])
            if snum == 0 and last_sent_num is not None and last_sent_num != 0:
                current_para += 1
            paragraph_ids.append(current_para)
            last_sent_num = snum

        df['paragraph_id'] = paragraph_ids

        annotations = []
        for (para_id, sent_num), group in df.groupby(['paragraph_id', 'Sentence Number']):
            sent_anns = {
                i: {'word': str(row['Word']), 'tag': str(row['Tag'])}
                for i, (_, row) in enumerate(group.iterrows())
            }
            annotations.append({
                'paragraph_id':    int(para_id),
                'sentence_number': int(sent_num),
                'annotations':     sent_anns,
            })

        filtered = [a for a in annotations if a['paragraph_id'] not in processed_ids]

        return JsonResponse({'status': 'success', 'annotations': filtered, 'filename': os.path.basename(file_path)})

    except Exception as e:
        print(traceback.format_exc())
        return JsonResponse({'status': 'error', 'message': str(e)})


@csrf_exempt
@login_required(login_url='')
def submit_validation(request):
    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'POST required'})

    try:
        data                  = json.loads(request.body)
        domain                = data.get('domain', 'Gen')
        annotations           = data.get('annotations', [])
        is_valid              = data.get('isValid', True)
        processed_paragraphs  = data.get('processed_paragraphs', [])
        cfg                   = _get_domain_cfg(domain)

        if not annotations:
            return JsonResponse({'status': 'error', 'message': 'No annotations provided'})

        if processed_paragraphs:
            _store_processed_paragraphs(domain, processed_paragraphs)

        if is_valid:
            output_path = cfg['final_file']
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            _save_annotations_to_excel(annotations, output_path)
            return JsonResponse({'status': 'success', 'message': 'Validation saved.'})

        else:
            # Invalid — write sentences back as a text file for re-annotation
            text_folder = cfg['text_dir']
            os.makedirs(text_folder, exist_ok=True)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            text_file = os.path.join(text_folder, f'invalid_{timestamp}.txt')

            with open(text_file, 'w', encoding='utf-8') as fh:
                for ann in annotations:
                    words  = [ann['annotations'][k]['word'] for k in sorted(ann['annotations'].keys(), key=int)]
                    line   = re.sub(r'\s+([,.!?;:])', r'\1', ' '.join(words))
                    fh.write(line + '\n')

            return JsonResponse({'status': 'success', 'message': 'Invalid annotation saved for re-annotation.'})

    except Exception as e:
        print(traceback.format_exc())
        return JsonResponse({'status': 'error', 'message': str(e)})


@login_required(login_url='')
def skip_annotation(request):
    """Alias to get_annotations — frontend can use current_index if needed."""
    return get_annotations(request)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _store_processed_paragraphs(domain, paragraph_ids):
    processed_file = os.path.join(settings.BASE_DIR, 'tagproject', f'processed_paragraphs_{domain.lower()}.json')
    existing = []
    if os.path.exists(processed_file):
        try:
            with open(processed_file, 'r') as f:
                existing = json.load(f)
        except Exception:
            existing = []
    existing = list(set(existing + paragraph_ids))
    with open(processed_file, 'w') as f:
        json.dump(existing, f)


def _save_annotations_to_excel(annotations, output_path):
    existing_records = []
    if os.path.exists(output_path):
        try:
            existing_records = pd.read_excel(output_path).to_dict('records')
        except Exception as e:
            print(f'Could not read existing Excel: {e}')

    new_records = []
    for ann in annotations:
        para_id  = ann.get('paragraph_id', '')
        sent_num = ann.get('sentence_number', '')
        for idx, word_data in ann.get('annotations', {}).items():
            new_records.append({
                'paragraph_id':    para_id,
                'sentence_number': sent_num,
                'word_index':      idx,
                'word':            word_data.get('word', ''),
                'tag':             word_data.get('tag', 'O'),
            })

    pd.DataFrame(existing_records + new_records).to_excel(output_path, index=False)