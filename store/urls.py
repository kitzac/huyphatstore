from django.urls import path
from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('login/', views.login, name='login'),
    path('register/', views.register, name='register'),
    path('smartphone/', views.smartphone, name='smartphone'),
    path('products/', views.product_list, name='product_list'),
    path('search/', views.search_products, name='search_products'),
    path('api/search-suggestions/', views.search_suggestions, name='search_suggestions'),
    path('api/chatbot/', views.chatbot_response, name='chatbot_response'),
    path('products/<int:product_id>/', views.product_detail, name='product_detail'),
    path('logout/', views.logout, name='logout'),
    path('info/', views.info, name='info'),
    path('profile/edit/', views.edit_profile, name='edit_profile'),
    path('profile/change-password/', views.change_password, name='change_password'),
    path('contact/', views.contact, name='contact'),
    path('buy-now/<int:product_id>/', views.checkout, name='checkout'),
    path('checkout-cart/', views.checkout_cart, name='checkout_cart'),
    path('orders/', views.order_list, name='order_list'),
    path('order/<int:order_id>/payment/', views.order_payment, name='order_payment'),
    path('order/<int:order_id>/status/', views.order_status, name='order_status'),
    path('order/<int:order_id>/confirm-received/', views.confirm_order_received, name='confirm_order_received'),
    path('api/confirm-payment/', views.confirm_payment_api, name='confirm_payment_api'),
    # Cart URLs
    path('cart/', views.view_cart, name='view_cart'),
    path('add-to-cart/', views.add_to_cart, name='add_to_cart'),
    path('remove-from-cart/<int:product_id>/', views.remove_from_cart, name='remove_from_cart'),
    path('update-cart/', views.update_cart, name='update_cart'),
    path('clear-cart/', views.clear_cart, name='clear_cart'),
]