import logging
import sentry_sdk

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.db import models
from django.utils.encoding import force_bytes
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.http import urlsafe_base64_encode
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from utils.throttles import AuthAttemptThrottle
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import NotFound
from django.core.paginator import InvalidPage

MSG_INTERNAL_ERROR = 'Errore interno del server.'
MSG_PROFILE_NOT_FOUND = 'Il profilo non esiste.'

from events.models import Subscription, EventOrganizer
from events.serializers import SubscriptionSerializer, OrganizedEventSerializer
from profiles.models import Profile, Document
from profiles.serializers import DocumentCreateSerializer, DocumentEditSerializer, ProfileFullEditSerializer
from profiles.serializers import ProfileListViewSerializer, ProfileCreateSerializer, ProfileDetailViewSerializer
from profiles.tokens import email_verification_token
from users.models import User
from users.serializers import UserGroupEditSerializer
from utils.permissions import user_is_board

logger = logging.getLogger(__name__)
SCHEME_HOST = settings.SCHEME_HOST

# Dynamically collect searchable Profile fields (char/text/email)
SEARCHABLE_PROFILE_FIELDS = [
    f.name for f in Profile._meta.get_fields()
    if hasattr(f, 'attname') and isinstance(f, (models.CharField, models.TextField, models.EmailField))
    and f.name not in ['password']
]


def get_action_permissions(action, user):
    """
    Returns True if the user has permission for the specified action.
    """
    if action == 'profile_detail_patch':
        return user.has_perm('profiles.change_profile')
    if action == 'profile_detail_delete':
        return user_is_board(user)
    if action == 'document_patch':
        return user.has_perm('profiles.change_document')
    if action == 'document_delete':
        return user.has_perm('profiles.delete_document')
    return True


# Endpoint to retrieve a list of Erasmus or ESNers profiles. Pagination is implemented
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def profile_list(request, is_esner):
    profiles = Profile.objects.filter(is_esner=is_esner)
    # Ordering (simplified whitelist + composite handling)
    ordering_param = request.GET.get('ordering', '-created_at').strip()
    if ordering_param:
        desc = ordering_param.startswith('-')
        base = ordering_param.lstrip('-')
        normalized = base.replace('.', '__')
        if normalized.split('__')[0] == 'user':  # would leak password/privilege ordering
            normalized = 'created_at'

        if base == 'fullPhoneNumber':
            order_expressions = [
                ('-phone_prefix' if desc else 'phone_prefix'),
                ('-phone_number' if desc else 'phone_number'),
            ]
        elif base == 'fullWANumber':
            order_expressions = [
                ('-whatsapp_prefix' if desc else 'whatsapp_prefix'),
                ('-whatsapp_number' if desc else 'whatsapp_number'),
            ]
        elif base == 'document':
            # DB-side annotation of latest enabled document number
            latest_doc_number_sq = Subquery(
                Document.objects.filter(
                    profile=OuterRef('pk'),
                    enabled=True
                ).order_by('-created_at').values('number')[:1]
            )
            profiles = profiles.annotate(
                _latest_doc_number=Coalesce(latest_doc_number_sq, Value(''))
            )
            order_expressions = ['-_latest_doc_number' if desc else '_latest_doc_number']
        else:
            order_expressions = [f'-{normalized}' if desc else normalized]

        if order_expressions:
            profiles = profiles.order_by(*order_expressions)
    else:
        profiles = profiles.order_by('-created_at')

    search = request.GET.get('search', '').strip()
    if search:
        # Support multi-token search: each token must appear in at least one field (AND across tokens)
        tokens = [t for t in search.split() if t]
        for token in tokens:
            token_q = Q()
            for field_name in SEARCHABLE_PROFILE_FIELDS:
                print(f"Searching in field: {field_name}")
                token_q |= Q(**{f"{field_name}__icontains": token})
            # Extra related / composite fields
            token_q |= Q(esncard__number__icontains=token)
            token_q |= Q(document__enabled=True, document__number__icontains=token)
            token_q |= Q(phone_prefix__icontains=token) | Q(phone_number__icontains=token)
            token_q |= Q(whatsapp_prefix__icontains=token) | Q(whatsapp_number__icontains=token)
            profiles = profiles.filter(token_q)
        profiles = profiles.distinct()

    # Filter by user's group (only if ESNer)
    if is_esner:
        group_param = request.GET.get('group', '')
        if group_param:
            group_names = [g.strip() for g in group_param.split(',') if g.strip()]
            if group_names:
                user_profile_ids = User.objects.filter(groups__name__in=group_names) \
                    .values_list('profile__id', flat=True).distinct()
                profiles = profiles.filter(id__in=user_profile_ids)

    # Updated ESNcard validity multi-selection filtering (union logic)
    esncard_validity_param = request.GET.get('esncardValidity', '')
    if esncard_validity_param:
        validity_values = [v.strip() for v in esncard_validity_param.split(',') if v.strip()]
        profiles = profiles.prefetch_related('esncard_set')
        profiles_list = list(profiles)
        union_ids = set()
        for profile in profiles_list:
            card = profile.latest_esncard
            if card:
                if card.is_valid and 'valid' in validity_values:
                    union_ids.add(profile.id)
                elif not card.is_valid and 'expired' in validity_values:
                    union_ids.add(profile.id)
            else:
                if 'absent' in validity_values:
                    union_ids.add(profile.id)
        profiles = profiles.filter(id__in=union_ids) if union_ids else profiles.none()

    paginator = PageNumberPagination()
    paginator.page_size_query_param = 'page_size'
    try:
        page = paginator.paginate_queryset(profiles, request=request)
    except (NotFound, InvalidPage):
        return Response({'error': 'Invalid page.'}, status=400)
    serializer = ProfileListViewSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)
def _send_verification_email(profile):
    """
    Send the email-verification link for `profile` to `profile.email`.
    Italian text for ESNers, English for Erasmus. Returns the user-facing success message.
    Raises on send failure (send_mail with fail_silently=False).
    """
    uid = urlsafe_base64_encode(force_bytes(profile.pk))
    token = email_verification_token.make_token(profile)
    verification_link = f"{SCHEME_HOST}/verify-email/{uid}/{token}"

    if profile.is_esner:
        subject = "Verifica email per ESN Polimi"
        html_content = f"""
            <html>
            <body>
                <h2>Benvenuto/a in ESN Polimi!</h2>
                <p>Per favore, clicca sul seguente link per verificare la tua email:</p>
                <p><a href="{verification_link}" style="background-color:#1a73e8; color:white; padding:10px 20px; text-decoration:none; border-radius:4px; display:inline-block;">Verifica indirizzo email</a></p>
                <p>Se il pulsante non funziona, copia e incolla questo URL nel tuo browser:</p>
                <p>{verification_link}</p>
                <p>Questo link scadrà tra 7 giorni.</p>
            </body>
            </html>
            """
        success_message = "Email di verifica inviata. Controlla la tua casella di posta per completare la registrazione."
    else:
        subject = "Email verification for ESN Polimi"
        html_content = f"""
            <html>
            <body>
                <h2>Welcome to ESN Polimi!</h2>
                <p>Please click the following link to verify your email:</p>
                <p><a href="{verification_link}" style="background-color:#1a73e8; color:white; padding:10px 20px; text-decoration:none; border-radius:4px; display:inline-block;">Verify Email Address</a></p>
                <p>If the button doesn't work, copy and paste this URL into your browser:</p>
                <p>{verification_link}</p>
                <p>This link will expire in 7 days.</p>
            </body>
            </html>
            """
        success_message = "Verification email sent. Check your inbox to complete registration."

    # Plain HTML email (empty text fallback)
    send_mail(
        subject=subject,
        message='',
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[profile.email],
        html_message=html_content,
        fail_silently=False
    )
    logger.info(f"Email sent to {profile.email}")
    return success_message


@api_view(['POST'])
@throttle_classes([AuthAttemptThrottle])
def initiate_profile_creation(request):
    data = request.data

    # Enforce esnpolimi.it domain for ESNer registration
    is_esner = data.get('is_esner', False)
    email = data.get('email', '')
    if is_esner and (not isinstance(email, str) or not email.endswith('@esnpolimi.it')):
        return Response({'email': 'Solo email @esnpolimi.it sono ammesse per la registrazione.'}, status=400)

    # Validate data but don't save yet
    profile_serializer = ProfileCreateSerializer(data=data)
    document_serializer = DocumentCreateSerializer(
        data={k[9:]: v for k, v in data.items() if k.startswith('document_')},
        partial=True
    )

    profile_valid = profile_serializer.is_valid()
    document_valid = document_serializer.is_valid()

    if profile_valid and document_valid:
        with transaction.atomic():
            # Store validated data, set flags and create profile
            profile_data = profile_serializer.validated_data.copy()
            profile_data['enabled'] = False
            profile_data['email_is_verified'] = False
            if is_esner:
                profile_data['matricola_expiration'] = None  # Null for ESNers
            profile = Profile.objects.create(**profile_data)

            # Create document (disabled until email verification) and create it
            document_data = document_serializer.validated_data.copy()
            document_data['enabled'] = False
            Document.objects.create(profile=profile, **document_data)

            # Create user if ESN member
            is_esner = profile_data.get('is_esner', False)
            password = data.get('password')
            if is_esner and password:
                try:
                    user = User.objects.create_user(profile=profile, password=password)

                    aspiranti_group, created = Group.objects.get_or_create(name="Aspiranti")
                    user.save()  # Ensure user is saved before adding group
                    user.groups.add(aspiranti_group)
                    user.save()  # Explicit save after group assignment
                    logger.info(f"User created for profile {profile.email}")
                except Exception as e:
                    Document.objects.filter(profile=profile).delete()
                    profile.delete()
                    logger.exception(f"User creation failed for profile {profile.email}")
                    sentry_sdk.capture_exception(e)
                    return Response({"error": "User creation failed."}, status=500)

        try:
            success_message = _send_verification_email(profile)
        except Exception as e:
            logger.info(f"Email error: {str(e)}")
            sentry_sdk.capture_exception(e)
            error_message = "Errore nell'invio dell'email." if is_esner else "Error sending email."
            return Response({"error": error_message}, status=500)

        return Response({"message": success_message}, status=201)
    else:
        # Return validation errors
        errors = {}
        if not profile_valid:
            errors.update({k: v[0] for k, v in profile_serializer.errors.items()})
        if not document_valid:
            errors.update({'document_' + k: v[0] for k, v in document_serializer.errors.items()})
        return Response(errors, status=400)
@api_view(['GET'])
def verify_email_and_enable_profile(request, uid, token):
    # Get profile from uid
    try:
        uid = force_str(urlsafe_base64_decode(uid))
        profile = Profile.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, Profile.DoesNotExist):
        return Response({'error': 'Link di verifica non valido.'}, status=400)

    if profile.email_is_verified:
        if profile.is_esner:
            return Response({'message': 'Email già verificata.'}, status=200)
        else:
            return Response({'message': 'Email already verified.'}, status=200)

    if not email_verification_token.check_token(profile, token):
        if profile.is_esner:
            return Response({'error': 'Link di verifica non valido o scaduto.'}, status=400)
        else:
            return Response(
                {'error': 'Invalid or expired verification link. Please contact us at informatica@esnpolimi.it'},
                status=400)

    # Activate profile and related objects
    with transaction.atomic():
        profile.email_is_verified = True
        profile.enabled = True
        profile.save()

        # Enable document
        Document.objects.filter(profile=profile).update(enabled=True)

        # Activate user if esner
        if profile.is_esner:
            try:
                user = User.objects.get(profile=profile)
                user.is_active = True
                user.save()
            except User.DoesNotExist:
                return Response({'error': "L'utente associato a questo profilo non esiste."}, status=500)

    # Send confirmation email to secretary if ESNer has confirmed its email
    if profile.is_esner:
        try:
            send_mail(
                subject="Nuova iscrizione ESNer a gestionale completata",
                message=f"L'ESNer {profile.name} {profile.surname} ({profile.email}) ha completato la sua iscrizione a gestionale e verificato la sua email.",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=["segretario@esnpolimi.it"],
                fail_silently=False
            )
        except Exception as e:
            logger.exception("Errore invio email segretario")
            sentry_sdk.capture_exception(e)
            # Do not block the response for secretary email errors

    return Response({'message': 'Email verificata e profilo attivato con successo!'})

    return Response({'error': MSG_INTERNAL_ERROR}, status=500)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def manual_verify_profile_email(request, pk):
    """
    Board-only endpoint to manually mark profiles (Erasmus or ESNer) as email-verified and enabled.
    Useful when users do not complete email verification flow.
    """
    if not user_is_board(request.user):
        return Response({'error': 'Solo Board può attivare manualmente i profili.'}, status=403)

    try:
        profile = Profile.objects.get(pk=pk)
    except Profile.DoesNotExist:
        return Response({'error': MSG_PROFILE_NOT_FOUND}, status=404)

    if profile.enabled and profile.email_is_verified:
        return Response({'message': 'Profilo già attivo e email già verificata.'}, status=200)

    with transaction.atomic():
        profile.enabled = True
        profile.email_is_verified = True
        profile.save(update_fields=['enabled', 'email_is_verified'])
        Document.objects.filter(profile=profile).update(enabled=True)
            
        if profile.is_esner:
            try:
                user = User.objects.get(profile=profile)
                user.is_active = True
                user.save()
            except User.DoesNotExist:
                logger.error(f"manual_verify_profile_email: No User found for is_esner profile {profile.pk}")
                profile.enabled = False
                profile.email_is_verified = False
                profile.save(update_fields=['enabled', 'email_is_verified'])
                Document.objects.filter(profile=profile).update(enabled=False)
                return Response({'error': 'L\'utente associato a questo profilo non esiste. Impossibile attivare il profilo.'}, status=409)

    profile_type_label = 'ESNer' if profile.is_esner else 'Erasmus'
    return Response({'message': f'Profilo {profile_type_label} attivato e email verificata manualmente.'}, status=200)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([AuthAttemptThrottle])
def resend_verification_email(request, pk):
    """
    Resend the verification email to an unverified profile (Erasmus or ESNer).
    Any authenticated user may call it. No state change: a fresh token is generated,
    earlier links stay valid until expiry.
    """
    try:
        profile = Profile.objects.get(pk=pk)
    except Profile.DoesNotExist:
        return Response({'error': MSG_PROFILE_NOT_FOUND}, status=404)

    if profile.email_is_verified:
        return Response({'error': 'Email già verificata.'}, status=400)

    try:
        _send_verification_email(profile)
    except Exception as e:
        logger.exception(f"resend_verification_email: send failed for profile {profile.pk}")
        sentry_sdk.capture_exception(e)
        return Response({'error': "Errore nell'invio dell'email."}, status=500)

    return Response({'message': f'Email di verifica reinviata a {profile.email}.'}, status=200)
# Endpoint to view in detail, edit, delete a profile
@api_view(['GET', 'PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def profile_detail(request, pk):
    try:
        profile = Profile.objects.get(pk=pk)
        if request.method == 'GET':
            serializer = ProfileDetailViewSerializer(profile)
            data = serializer.data
            # expose if there are subscriptions to gate deletion on frontend
            data['has_subscriptions'] = Subscription.objects.filter(profile=profile).exists()
            return Response(data)

        elif request.method == 'PATCH':
            if not get_action_permissions('profile_detail_patch', request.user):
                return Response({'error': 'Non hai i permessi per modificare questo profilo.'}, status=403)
            payload = request.data.copy()
            serializer = ProfileFullEditSerializer(profile, data=payload, partial=True)
            if serializer.is_valid():
                requested_email = serializer.validated_data.get('email')
                email_changed = requested_email is not None and requested_email != profile.email
                if email_changed and profile.email_is_verified:
                    return Response({'email': 'Non puoi modificare una email già verificata.'}, status=400)
                if email_changed and profile.is_esner and not requested_email.endswith('@esnpolimi.it'):
                    return Response({'email': 'Solo email @esnpolimi.it sono ammesse per gli ESNer.'}, status=400)

                user_snapshot = None
                if email_changed:
                    with transaction.atomic():
                        linked_user = User.objects.filter(profile=profile).first()
                        if linked_user:
                            user_snapshot = {
                                'password': linked_user.password,
                                'is_staff': linked_user.is_staff,
                                'date_joined': linked_user.date_joined,
                                'last_login': linked_user.last_login,
                                'can_manage_casse': linked_user.can_manage_casse,
                                'can_view_casse_import': linked_user.can_view_casse_import,
                                'can_manage_content': linked_user.can_manage_content,
                                'groups': list(linked_user.groups.all()),
                                'user_permissions': list(linked_user.user_permissions.all()),
                            }
                            linked_user.delete()

                        serializer.save()

                        if user_snapshot:
                            linked_user = User.objects.create(
                                profile=profile,
                                password=user_snapshot['password'],
                                is_staff=user_snapshot['is_staff'],
                                date_joined=user_snapshot['date_joined'],
                                last_login=user_snapshot['last_login'],
                                can_manage_casse=user_snapshot['can_manage_casse'],
                                can_view_casse_import=user_snapshot['can_view_casse_import'],
                                can_manage_content=user_snapshot['can_manage_content'],
                            )
                            linked_user.groups.set(user_snapshot['groups'])
                            linked_user.user_permissions.set(user_snapshot['user_permissions'])
                else:
                    serializer.save()

                group_name = payload.get('group')
                if group_name is not None:
                    try:
                        user = User.objects.get(profile=profile)
                    except User.DoesNotExist:
                        logger.error(f"Errore: Utente non trovato per il profilo esner {profile.id}")
                        return Response({'error': "L'utente associato a questo profilo non esiste."}, status=400)

                    current_group_obj = user.groups.first()
                    current_group = current_group_obj.name if current_group_obj else None

                    # Only allow change if requested group is different
                    if current_group != group_name:
                        # Permission logic
                        allowed = False
                        error_msg = None
                        requester_group_obj = request.user.groups.first()
                        requester_group = requester_group_obj.name if requester_group_obj else None

                        if current_group == "Aspiranti" and (group_name in ["Attivi", "Board"]):
                            if requester_group in ["Board"]:
                                allowed = True
                            else:
                                error_msg = "Solo membri Board possono promuovere Aspiranti ad Attivi/Board."
                        elif "Board" in (current_group, group_name):
                            if requester_group == "Board":
                                allowed = True
                            else:
                                error_msg = "Solo membri Board possono assegnare o rimuovere il ruolo Board."
                        else:
                            allowed = True  # Other transitions allowed

                        if allowed:
                            group_serializer = UserGroupEditSerializer(user, data={'group': group_name}, partial=True)
                            if group_serializer.is_valid():
                                group_serializer.save()
                            else:
                                return Response(group_serializer.errors, status=400)
                        else:
                            return Response({'error': error_msg}, status=403)
                response_serializer = ProfileDetailViewSerializer(profile)
                return Response(response_serializer.data)
            return Response(serializer.errors, status=400)

        elif request.method == 'DELETE':
            if not get_action_permissions('profile_detail_delete', request.user):
                return Response({'error': 'Non hai i permessi per eliminare questo profilo.'}, status=401)
            if Subscription.objects.filter(profile=profile).exists():
                return Response({'error': 'Impossibile eliminare il profilo: prima elimina tutte le iscrizioni associate.'}, status=400)
            # Hard delete: remove related User (if ESNer) and Documents, then delete Profile
            if profile.is_esner:
                User.objects.filter(profile=profile).delete()
            Document.objects.filter(profile=profile).delete()
            profile.delete()
            return Response({'message': 'Profilo eliminato definitivamente.'}, status=200)
        else:
            return Response({'error': 'Metodo non supportato.'}, status=405)
    except Profile.DoesNotExist:
        return Response({'error': MSG_PROFILE_NOT_FOUND}, status=404)
# Endpoint to create document
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def document_creation(request):
    document_serializer = DocumentCreateSerializer(data=request.data, partial=True)

    if document_serializer.is_valid():
        document_serializer.save()
        return Response(document_serializer.data, status=200)

    else:
        return Response(document_serializer.errors, status=400)
@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated])
def document_detail(request, pk):
    try:
        document = Document.objects.get(pk=pk)
        if request.method == 'PATCH':
            if not get_action_permissions('document_patch', request.user):
                return Response({'error': 'Non hai i permessi per modificare questo documento.'}, status=403)
            document_serializer = DocumentEditSerializer(document, data=request.data, partial=True)
            if document_serializer.is_valid():
                document_serializer.save()
                return Response(status=200)
            else:
                return Response(document_serializer.errors, status=400)
        elif request.method == 'DELETE':
            if not get_action_permissions('document_delete', request.user):
                return Response({'error': 'Non hai i permessi per eliminare questo documento.'}, status=403)
            document.delete()
            return Response(status=200)
        else:
            return Response({'error': 'Metodo non supportato.'}, status=405)
    except Document.DoesNotExist:
        return Response({'error': 'Il documento non esiste.'}, status=404)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def search_profiles(request):
    query = request.GET.get('q', '').strip()
    valid_only = request.GET.get('valid_only', 'false').lower() == 'true'
    esner_only = request.GET.get('esner_only', 'false').lower() == 'true'

    if len(query) < 2:
        return Response({"results": []})

    # Search by name, surname, or esncard
    tokens = query.split()
    q_filter = Q()
    for token in tokens:
        q_filter &= (
                Q(name__icontains=token) |
                Q(surname__icontains=token) |
                Q(esncard__enabled=True, esncard__number__icontains=token)
        )
    profiles = Profile.objects.filter(q_filter).distinct()

    if valid_only:
        profiles = profiles.filter(enabled=True, email_is_verified=True)

    if esner_only:
        profiles = profiles.filter(is_esner=True)

    # Order by most relevant (exact matches first, then contains)
    profiles = profiles.order_by('-created_at')

    paginator = PageNumberPagination()
    paginator.page_size_query_param = 'page_size'
    page = paginator.paginate_queryset(profiles, request=request)
    serializer = ProfileListViewSerializer(page, many=True)
    return paginator.get_paginated_response(serializer.data)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def profile_subscriptions(request, pk):
    """
    Returns all subscriptions for a given profile, with event and list info.
    Requires object-level permission: user must be the profile owner, staff, or Board member.
    """
    try:
        profile = Profile.objects.get(pk=pk)
        
        # Object-level permission check: requester must be owner, staff, or Board member
        is_owner = False
        try:
            requester_profile = request.user.profile
            is_owner = (requester_profile.id == profile.id)
        except (AttributeError, Profile.DoesNotExist):
            pass
        
        is_staff = request.user.is_staff
        is_board = request.user.groups.filter(name='Board').exists()
        
        if not (is_owner or is_staff or is_board):
            return Response(
                {'error': 'Non hai i permessi per visualizzare le iscrizioni di questo profilo.'},
                status=403
            )
        
        subs = Subscription.objects.filter(profile_id=pk).select_related('event', 'list')
        serializer = SubscriptionSerializer(subs, many=True)
        return Response(serializer.data, status=200)
    except Profile.DoesNotExist:
        return Response({'error': 'Profilo non trovato.'}, status=404)
@api_view(['POST'])
@throttle_classes([AuthAttemptThrottle])
def check_erasmus_email(request):
    """
    Public endpoint to check if an email belongs to an Erasmus profile.
    """
    email = request.data.get('email', '').strip().lower()
    if not email:
        return Response({'error': 'Email required.'}, status=400)
    
    # Check if any profile exists with this email
    profile_exists = Profile.objects.filter(email__iexact=email).first()
    
    if not profile_exists:
        # Email doesn't exist at all
        return Response({'error': 'email_not_found', 'message': 'This email does not belong to a registered Erasmus user.'}, status=200)
    
    # Check if profile is active and verified
    if not profile_exists.enabled or not profile_exists.email_is_verified:
        # Email exists but is not active/verified  
        return Response({'error': 'email_not_active', 'message': 'This email is not active. Please verify your email or contact support.'}, status=200)
    
    # Email exists and is active - return profile data
    latest_esncard = profile_exists.latest_esncard
    esncard_status = 'absent'
    if latest_esncard:
        esncard_status = 'valid' if latest_esncard.is_valid else 'expired'
    res = {
        'id': profile_exists.id,
        'email': profile_exists.email,
        'esncard_number': latest_esncard.number if latest_esncard else '',
        'esncard_status': esncard_status,
    }
    return Response(res, status=200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def profile_organized_events(_, pk):
    """
    Returns a list of events organized by the profile (for ESNers).
    """
    organizers = EventOrganizer.objects.filter(profile_id=pk).select_related('event')
    data = [
        {
            'event_id': org.event.id,
            'event_name': org.event.name,
            'event_date': org.event.date,
            'is_lead': org.is_lead
        }
        for org in organizers
    ]
    serializer = OrganizedEventSerializer(data, many=True)
    return Response(serializer.data)
