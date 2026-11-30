from django.urls import path
from events import views

urlpatterns = [

    # Endpoint to retrieve list of events
    path('events/', views.events_list),

    # Endpoint to create event
    path('event/', views.event_creation),

    # Endpoint to edit/view/delete event in detail
    path('event/<str:pk>/', views.event_detail),

    # Endpoint to create subscription
    path('subscription/', views.subscription_create),

    # Endpoint to edit/view/delete subscription in detail
    path('subscription/<str:pk>/', views.subscription_detail),

    # Endpoint to move subscriptions to another list
    path('move-subscriptions/', views.move_subscriptions),

    # Endpoint to print liberatorie for an event
    path('event/<str:event_id>/printable_liberatorie/', views.printable_liberatorie),

    # Endpoint to generate liberatorie PDF
    path('generate_liberatorie_pdf/', views.generate_liberatorie_pdf),

    # Public endpoint to retrieve event form configuration
    path('event/<str:event_id>/form/', views.event_form_view),

    # Public endpoint to check event form status (full/available)
    path('event/<str:event_id>/formstatus/', views.event_form_status),

    # Public endpoint to submit event form
    path('event/<str:event_id>/formsubmit/', views.event_form_submit),

    # Endpoint to check subscription payment status
    path('subscription/<str:pk>/status/', views.subscription_payment_status),

    # Endpoint to process subscription payment
    path('subscription/<str:pk>/process_payment/', views.subscription_process_payment),

    # Organizer endpoints to send/resend (or regenerate if expired) payment links
    path('subscription/<str:pk>/send_payment_link/', views.subscription_send_payment_link),
    path('send-payment-links/', views.send_payment_links),

    # Public endpoint resolving the event's current WhatsApp group link (signed token required)
    path('subscription/<str:pk>/whatsapp/', views.subscription_whatsapp_link),

    # Public webhook endpoint for SumUp
    path('sumup/webhook/', views.sumup_webhook),

    # Endpoint to edit form or additional fields data
    path('subscription/<str:pk>/edit_formfields/', views.subscription_edit_formfields),

    # ===== Many-to-Many Shared Lists Endpoints =====
    # Endpoint to link lists from one event to another
    path('link-lists/', views.link_event_to_lists),

    # Endpoint to get events available for sharing lists
    path('available-for-sharing/', views.available_events_for_sharing),

]
