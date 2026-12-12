from django.urls import path

from .views import admin, auth, content, finance, inbox, marketplace, mycard, nfc, overview, premade, subscribers

app_name = "staff"

urlpatterns = [
    path("login", auth.staff_login, name="login"),
    path("2fa", auth.two_factor, name="two_factor"),
    path("logout", auth.staff_logout, name="logout"),
    path("", overview.home, name="home"),
    # staff cards: everyone's own, and the company card behind the landing page's phones
    path("my-card/", mycard.my_card, name="my_card"),
    path("company-card/", mycard.landing, name="landing"),
    path("company-card/<str:kind>/add/", mycard.landing_item, name="landing_add"),
    path("company-card/<str:kind>/<int:pk>/edit/", mycard.landing_item, name="landing_edit"),
    path("company-card/<str:kind>/<int:pk>/delete/", mycard.landing_item_delete, name="landing_delete"),
    path("card-links/<int:link_id>/<str:action>/", mycard.social_action, name="social_action"),
    # subscribers
    path("subscribers/", subscribers.subscribers, name="subscribers"),
    path("subscribers/<int:pk>/", subscribers.subscriber, name="subscriber"),
    path("subscribers/<int:pk>/activate/", subscribers.activate, name="activate"),
    path("subscribers/<int:pk>/suspend/", subscribers.suspend, name="suspend"),
    path("subscribers/<int:pk>/reset-password/", subscribers.reset_customer_password, name="reset_customer_password"),
    path("subscribers/<int:pk>/change-email/", subscribers.change_customer_email, name="change_customer_email"),
    path("subscribers/<int:pk>/plan/", subscribers.change_plan, name="change_plan"),
    path("cards/<int:pk>/", subscribers.card_preview, name="card_preview"),
    path("cards/<int:pk>/edit/", subscribers.card_edit, name="card_edit"),
    path("cards/<int:pk>/suspend/", subscribers.suspend_card, name="suspend_card"),
    # finance
    path("payments/", finance.payments, name="payments"),
    path("payments/export.<str:fmt>", finance.payments_export, name="payments_export"),
    path("payments/<int:pk>/", finance.payment_detail, name="payment"),
    path("payments/<int:pk>/refund/", finance.refund, name="refund"),
    path("reports/finance/", finance.report, name="finance_report"),
    path("promo-codes/", finance.promo_codes, name="promo_codes"),
    path("promo-codes/<int:pk>/", finance.promo_edit, name="promo_edit"),
    # nfc
    path("nfc/", nfc.orders, name="nfc_orders"),
    path("nfc/<int:pk>/", nfc.order_detail, name="nfc_detail"),
    path("nfc/<int:pk>/status/", nfc.order_status, name="nfc_status"),
    path("nfc/<int:pk>/proof/", nfc.order_proof, name="nfc_proof"),
    path("nfc/<int:pk>/quality/", nfc.order_quality, name="nfc_quality"),
    path("nfc/<int:pk>/note/", nfc.order_note, name="nfc_note"),
    path("nfc/<int:pk>/file/<str:which>/", nfc.order_file, name="nfc_file"),
    # pre-made cards sold in shops
    path("premade-cards/", premade.batches, name="premade"),
    path("premade-cards/<int:pk>/", premade.batch_detail, name="premade_batch"),
    path("premade-cards/<int:pk>/pack.csv", premade.pack_csv, name="premade_pack_csv"),
    path("premade-cards/<int:pk>/pack.zip", premade.pack_zip, name="premade_pack_zip"),
    path("premade-cards/<int:pk>/reissue/", premade.reissue, name="premade_reissue"),
    path("premade-cards/cards/<int:pk>/void/", premade.void, name="premade_void"),
    # messages between admins
    path("messages/", inbox.inbox, name="messages"),
    path("messages/new/", inbox.new, name="message_new"),
    path("messages/<int:pk>/", inbox.thread, name="message"),
    # support, reports, gallery, email
    path("support/", content.support_list, name="support"),
    path("support/<int:pk>/", content.support_detail, name="support_detail"),
    path("reports/", content.reports, name="reports"),
    path("reports/<int:pk>/", content.report_action, name="report_action"),
    path("gallery/", content.gallery, name="gallery"),
    path("gallery/<int:pk>/", content.gallery_edit, name="gallery_edit"),
    path("gallery/<int:pk>/action/", content.gallery_action, name="gallery_action"),
    path("reviews/", content.reviews, name="reviews"),
    path("reviews/<int:pk>/action/", content.review_action, name="review_action"),
    path("email/", content.email_subscribers, name="email"),
    # the shop marketplace
    path("marketplace/", marketplace.shops, name="marketplace"),
    path("marketplace/<int:pk>/", marketplace.shop, name="marketplace_shop"),
    path("marketplace/<int:pk>/hide/", marketplace.hide_shop, name="marketplace_hide_shop"),
    path("marketplace/products/<int:pk>/hide/", marketplace.hide_product, name="marketplace_hide_product"),
    path("marketplace/categories/", marketplace.categories, name="marketplace_categories"),
    path("marketplace/categories/<int:pk>/", marketplace.category_edit, name="marketplace_category"),
    # main admin
    path("settings/", admin.settings_view, name="settings"),
    path("settings/plans/", admin.plans, name="plans"),
    path("settings/plans/<int:pk>/", admin.plan_edit, name="plan_edit"),
    path("settings/pricing/", admin.pricing, name="pricing"),
    path("admins/", admin.admins, name="admins"),
    path("admins/<int:pk>/", admin.admin_update, name="admin_update"),
    path("admins/<int:pk>/card/", mycard.member_card, name="admin_card"),
    path("audit/", admin.audit, name="audit"),
]
