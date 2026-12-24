import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import InventoryMovement, Order, Product, User
from .services.inventory import (
    InsufficientStock,
    adjust_product_stock,
    create_order_with_stock,
    release_order_stock,
)
from .services.order_payments import expire_order_if_due


class InventoryManagementTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create(
            name="Inventory Customer",
            email="inventory@example.com",
            password="not-used",
            phone="0123456789",
        )
        self.product = Product.objects.create(
            name="Inventory Phone",
            price=1000000,
            stock_quantity=5,
            low_stock_threshold=2,
        )
        session = self.client.session
        session["user_id"] = self.customer.pk
        session["user_name"] = self.customer.name
        session.save()

    def test_inventory_form_lists_products_as_checkboxes_without_reason_input(self):
        admin_user = get_user_model().objects.create_superuser(
            username="inventory-form-admin",
            email="inventory-form-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("admin:inventory_adjustment"))

        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertIn("products", form.fields)
        self.assertNotIn("reason", form.fields)
        self.assertContains(response, 'type="checkbox"')
        self.assertContains(response, 'id="inventory-select-all"')
        self.assertContains(response, 'id="inventory-deselect-all"')
        self.assertContains(response, self.product.name)
        self.assertContains(response, "Tìm sản phẩm...")

    def test_inventory_adjustment_records_actor_reason_and_resulting_balance(self):
        admin_user = get_user_model().objects.create_superuser(
            username="inventory-admin",
            email="inventory-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse("admin:inventory_adjustment"),
            {
                "products": [self.product.pk],
                "quantity_change": "4",
            },
        )

        self.assertRedirects(
            response,
            reverse("admin:inventory_adjustment"),
            fetch_redirect_response=False,
        )
        self.product.refresh_from_db()
        movement = InventoryMovement.objects.get()
        self.assertEqual(self.product.stock_quantity, 9)
        self.assertEqual(movement.quantity_change, 4)
        self.assertEqual(movement.stock_after, 9)
        self.assertEqual(movement.reason, "Nhập hàng loạt từ trang quản lý tồn kho")
        self.assertEqual(movement.created_by, admin_user)

    def test_inventory_adjustment_applies_one_quantity_to_every_selected_product(self):
        admin_user = get_user_model().objects.create_superuser(
            username="inventory-batch-admin",
            email="inventory-batch-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)
        second_product = Product.objects.create(
            name="Second Inventory Phone",
            price=500000,
            stock_quantity=2,
        )

        response = self.client.post(
            reverse("admin:inventory_adjustment"),
            {
                "products": [self.product.pk, second_product.pk],
                "quantity_change": "10",
            },
        )

        self.assertRedirects(
            response,
            reverse("admin:inventory_adjustment"),
            fetch_redirect_response=False,
        )
        self.product.refresh_from_db()
        second_product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 15)
        self.assertEqual(second_product.stock_quantity, 12)
        self.assertEqual(
            list(
                InventoryMovement.objects.order_by("product_id").values_list(
                    "quantity_change", flat=True
                )
            ),
            [10, 10],
        )
        self.assertEqual(
            InventoryMovement.objects.filter(created_by=admin_user).count(),
            2,
        )

    def test_inventory_batch_rolls_back_if_any_product_would_go_negative(self):
        admin_user = get_user_model().objects.create_superuser(
            username="inventory-batch-rollback-admin",
            email="inventory-batch-rollback@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)
        second_product = Product.objects.create(
            name="Second Inventory Phone",
            price=500000,
            stock_quantity=1,
        )

        response = self.client.post(
            reverse("admin:inventory_adjustment"),
            {
                "products": [self.product.pk, second_product.pk],
                "quantity_change": "-2",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.product.refresh_from_db()
        second_product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)
        self.assertEqual(second_product.stock_quantity, 1)
        self.assertFalse(InventoryMovement.objects.exists())

    def test_inventory_history_changelist_renders_after_stock_adjustment(self):
        admin_user = get_user_model().objects.create_superuser(
            username="inventory-history-admin",
            email="inventory-history-admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)
        adjust_product_stock(
            self.product.pk,
            3,
            "Nhập hàng demo",
            actor=admin_user,
        )

        response = self.client.get("/admin/store/inventorymovement/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Nhập hàng demo")
        self.assertContains(response, self.product.name)
        self.assertContains(response, "+3")

    def test_adjustment_cannot_make_stock_negative(self):
        with self.assertRaises(InsufficientStock):
            adjust_product_stock(self.product.pk, -6, "Kiểm kê thiếu")

        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)
        self.assertFalse(InventoryMovement.objects.exists())

    def test_storefront_shows_stock_and_disables_purchase_when_sold_out(self):
        response = self.client.get(reverse("product_detail", args=[self.product.pk]))
        self.assertContains(response, "Còn hàng (5 sản phẩm).")

        self.product.stock_quantity = 0
        self.product.save(update_fields=["stock_quantity"])
        response = self.client.get(reverse("product_detail", args=[self.product.pk]))
        self.assertContains(response, "Sản phẩm hiện đã hết hàng.")
        self.assertContains(response, "onclick=\"buyNow")
        self.assertContains(response, "disabled")

    def test_add_to_cart_rejects_quantity_above_current_stock(self):
        response = self.client.post(
            reverse("add_to_cart"),
            data=json.dumps({"product_id": self.product.pk, "quantity": 6}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["available_stock"], 5)
        self.assertNotIn(str(self.product.pk), self.client.session.get("cart", {}))

    def test_checkout_uses_database_price_and_reserves_stock(self):
        session = self.client.session
        session["cart"] = {
            str(self.product.pk): {
                "name": self.product.name,
                "price": "1",
                "quantity": 2,
                "image": "",
            }
        }
        session.save()

        response = self.client.post(
            reverse("checkout_cart"),
            {
                "name": self.customer.name,
                "email": self.customer.email,
                "phone": self.customer.phone,
                "saved_address": "__new__",
                "address": "123 Inventory Street",
                "payment_method": "COD",
            },
        )

        order = Order.objects.get(user=self.customer)
        order_item = order.items.get()
        self.product.refresh_from_db()
        self.assertRedirects(
            response,
            reverse("order_payment", args=[order.pk]),
            fetch_redirect_response=False,
        )
        self.assertEqual(order.total_amount, 2000000)
        self.assertEqual(order_item.price, 1000000)
        self.assertEqual(self.product.stock_quantity, 3)
        self.assertTrue(order.stock_reserved)
        self.assertEqual(InventoryMovement.objects.get().quantity_change, -2)

    def test_checkout_fails_atomically_when_any_cart_line_is_short(self):
        second_product = Product.objects.create(
            name="Second Inventory Phone",
            price=500000,
            stock_quantity=1,
        )
        session = self.client.session
        session["cart"] = {
            str(self.product.pk): {"price": "1", "quantity": 1},
            str(second_product.pk): {"price": "1", "quantity": 2},
        }
        session.save()

        response = self.client.post(
            reverse("checkout_cart"),
            {
                "name": self.customer.name,
                "email": self.customer.email,
                "phone": self.customer.phone,
                "address": "123 Inventory Street",
                "payment_method": "COD",
            },
        )

        self.assertRedirects(response, reverse("view_cart"), fetch_redirect_response=False)
        self.assertFalse(Order.objects.filter(user=self.customer).exists())
        self.product.refresh_from_db()
        second_product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)
        self.assertEqual(second_product.stock_quantity, 1)
        self.assertFalse(InventoryMovement.objects.exists())

    def test_order_cancellation_restores_stock_only_once(self):
        order = create_order_with_stock(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Inventory Street",
            payment_method="vietqr",
            items=[(self.product.pk, 2)],
        )
        payment = order.payment_transactions.get()
        old_created_at = timezone.now() - timedelta(minutes=16)
        type(payment).objects.filter(pk=payment.pk).update(created_at=old_created_at)

        expire_order_if_due(order.pk)
        expire_order_if_due(order.pk)

        self.product.refresh_from_db()
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.assertFalse(order.stock_reserved)
        self.assertEqual(self.product.stock_quantity, 5)
        self.assertEqual(
            InventoryMovement.objects.filter(order=order, movement_type="release").count(),
            1,
        )

    def test_manual_order_stock_release_is_idempotent(self):
        order = create_order_with_stock(
            user=self.customer,
            customer_name=self.customer.name,
            customer_email=self.customer.email,
            customer_phone=self.customer.phone,
            customer_address="123 Inventory Street",
            payment_method="COD",
            items=[(self.product.pk, 1)],
        )

        self.assertTrue(release_order_stock(order.pk, "Khách hủy đơn"))
        self.assertFalse(release_order_stock(order.pk, "Lặp lại thao tác"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock_quantity, 5)
        self.assertEqual(
            InventoryMovement.objects.filter(order=order, movement_type="release").count(),
            1,
        )
