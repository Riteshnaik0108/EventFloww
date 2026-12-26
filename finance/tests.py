"""Tests for budgets, expenses, the approval workflow, receipts and the CSV export.

Run with:   python manage.py test finance
"""
import csv
import io
import os
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.support import BaseTestCase
from vendors.models import Vendor

from .models import BudgetAllocation, Expense, receipt_path
from .permissions import managed_events
from .services import FinanceError, budget_summary, change_status
from .templatetags.finance_extras import format_inr, percent_class

TEMP_MEDIA = tempfile.mkdtemp()
D = Decimal


class InrFilterTests(SimpleTestCase):
    def test_indian_digit_grouping(self):
        cases = {0: '₹0', 7: '₹7', 999: '₹999', 1000: '₹1,000', 12345: '₹12,345', 100000: '₹1,00,000',
                 1234567: '₹12,34,567', 123456789: '₹12,34,56,789'}
        for value, expected in cases.items():
            self.assertEqual(format_inr(value), expected)

    def test_decimals_and_rounding(self):
        self.assertEqual(format_inr(D('1234.5'), 2), '₹1,234.50')
        self.assertEqual(format_inr(D('999.5')), '₹1,000')

    def test_negative_and_bad_values(self):
        self.assertEqual(format_inr(-50000), '-₹50,000')
        self.assertEqual(format_inr(None), '')
        self.assertEqual(format_inr('abc'), '')

    def test_progress_bar_classes(self):
        self.assertEqual(percent_class(40), '')
        self.assertEqual(percent_class(90), 'warn')
        self.assertEqual(percent_class(101), 'over')
        self.assertEqual(percent_class(None), '')


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class FinanceTestCase(BaseTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.event.budget = D('100000')
        self.event.save()

    def make_expense(self, event=None, **kwargs):
        data = dict(event=event or self.event, title='Stage rental', category='av', amount=D('10000'),
                    expense_date=timezone.localdate(), created_by=self.manager)
        data.update(kwargs)
        return Expense.objects.create(**data)

    def expense_payload(self, **overrides):
        data = {'event': self.event.pk, 'title': 'Hall rental', 'category': 'venue', 'amount': '25000.50',
                'expense_date': timezone.localdate().isoformat(), 'vendor': '', 'payment_method': '',
                'invoice_number': 'INV-1', 'notes': ''}
        data.update(overrides)
        return data

    def pdf(self, name='bill.pdf', size=None):
        content = b'%PDF-1.4 receipt' if size is None else b'0' * size
        return SimpleUploadedFile(name, content, content_type='application/pdf')

    def make_vendor(self, name='Stagecraft AV', **kwargs):
        return Vendor.objects.create(name=name, category='av', created_by=self.manager, **kwargs)


class BudgetSummaryTests(FinanceTestCase):
    def test_only_approved_and_paid_count_as_spent(self):
        self.make_expense(amount=D('10000'), status='pending')
        self.make_expense(amount=D('20000'), status='approved')
        self.make_expense(amount=D('30000'), status='paid')
        self.make_expense(amount=D('99999'), status='rejected')
        s = budget_summary(self.event)
        self.assertEqual((s['budget'], s['spent'], s['paid'], s['pending']),
                         (D('100000'), D('50000'), D('30000'), D('10000')))
        self.assertEqual((s['remaining'], s['percent_used'], s['over_budget']), (D('50000'), 50, False))
        self.assertEqual(s['unpaid_approved'], D('20000'))

    def test_over_budget_flag(self):
        self.make_expense(amount=D('120000'), status='paid')
        s = budget_summary(self.event)
        self.assertTrue(s['over_budget'])
        self.assertEqual(s['remaining'], D('-20000'))

    def test_no_budget_means_no_percentage(self):
        self.event.budget = D('0')
        self.event.save()
        self.assertIsNone(budget_summary(self.event)['percent_used'])

    def test_planned_versus_actual_by_category(self):
        BudgetAllocation.objects.create(event=self.event, category='av', amount=D('15000'))
        BudgetAllocation.objects.create(event=self.event, category='venue', amount=D('40000'))
        self.make_expense(category='av', amount=D('20000'), status='approved')
        self.make_expense(category='decor', amount=D('5000'), status='paid')
        rows = {r['key']: r for r in budget_summary(self.event)['categories']}
        self.assertEqual((rows['av']['planned'], rows['av']['actual'], rows['av']['over']), (D('15000'), D('20000'), True))
        self.assertEqual((rows['venue']['planned'], rows['venue']['actual']), (D('40000'), D('0')))
        self.assertEqual(rows['decor']['planned'], D('0'))

    def test_timeline_is_cumulative(self):
        today = timezone.localdate()
        self.make_expense(amount=D('1000'), status='paid', expense_date=today - timedelta(days=2))
        self.make_expense(amount=D('2000'), status='approved', expense_date=today - timedelta(days=2))
        self.make_expense(amount=D('4000'), status='paid', expense_date=today)
        self.make_expense(amount=D('9999'), status='pending', expense_date=today)
        self.assertEqual(list(budget_summary(self.event)['timeline'].values()), [D('3000'), D('7000')])

    def test_allocation_totals(self):
        BudgetAllocation.objects.create(event=self.event, category='av', amount=D('30000'))
        s = budget_summary(self.event)
        self.assertEqual((s['allocated'], s['unallocated']), (D('30000'), D('70000')))


class WorkflowServiceTests(FinanceTestCase):
    def test_happy_path_pending_approved_paid(self):
        e = self.make_expense()
        e = change_status(e, 'approve', self.manager)
        self.assertEqual((e.status, e.approved_by), ('approved', self.manager))
        self.assertIsNotNone(e.approved_at)
        e = change_status(e, 'pay', self.manager)
        self.assertEqual(e.status, 'paid')
        self.assertIsNotNone(e.paid_at)

    def test_cannot_pay_before_approval(self):
        with self.assertRaises(FinanceError):
            change_status(self.make_expense(), 'pay', self.manager)

    def test_paid_is_final(self):
        e = self.make_expense(status='paid')
        for action in ('approve', 'reject', 'reopen', 'pay'):
            with self.assertRaises(FinanceError):
                change_status(e, action, self.admin)

    def test_unknown_action(self):
        with self.assertRaises(FinanceError):
            change_status(self.make_expense(), 'delete-everything', self.admin)

    def test_reject_and_reopen(self):
        e = change_status(self.make_expense(), 'reject', self.manager)
        self.assertEqual(e.status, 'rejected')
        e = change_status(e, 'reopen', self.manager)
        self.assertEqual((e.status, e.approved_by, e.approved_at), ('pending', None, None))

    def test_reopening_an_approved_expense_clears_the_approval(self):
        e = change_status(self.make_expense(), 'approve', self.manager)
        e = change_status(e, 'reopen', self.manager)
        self.assertEqual((e.status, e.approved_by), ('pending', None))

    def test_manager_cannot_approve_over_budget(self):
        self.make_expense(amount=D('80000'), status='approved')
        big = self.make_expense(title='Too big', amount=D('30000'))
        with self.assertRaises(FinanceError) as ctx:
            change_status(big, 'approve', self.manager)
        self.assertIn('over budget', str(ctx.exception))
        big.refresh_from_db()
        self.assertEqual(big.status, 'pending')

    def test_super_admin_can_approve_over_budget(self):
        self.make_expense(amount=D('80000'), status='approved')
        big = self.make_expense(title='Too big', amount=D('30000'))
        self.assertEqual(change_status(big, 'approve', self.admin).status, 'approved')

    def test_exactly_the_budget_is_allowed(self):
        e = self.make_expense(amount=D('100000'))
        self.assertEqual(change_status(e, 'approve', self.manager).status, 'approved')

    def test_pending_expenses_do_not_block_approval(self):
        self.make_expense(amount=D('90000'), status='pending')
        e = self.make_expense(title='Small', amount=D('90000'))
        self.assertEqual(change_status(e, 'approve', self.manager).status, 'approved')


class AccessTests(FinanceTestCase):
    def test_anonymous_is_sent_to_login(self):
        for name in ('finance_overview', 'expense_list', 'expense_create'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302)

    def test_participants_and_volunteers_are_blocked(self):
        e = self.make_expense()
        urls = [reverse('finance_overview'), reverse('expense_list'), reverse('expense_create'),
                reverse('finance_event', args=[self.event.pk]), reverse('expense_export'),
                reverse('expense_update', args=[e.pk]), reverse('expense_receipt', args=[e.pk])]
        for user in (self.participant, self.volunteer):
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403, url)

    def test_managed_events_scope(self):
        foreign = self.make_event(title='Foreign', created_by=self.manager2)
        self.assertEqual(set(managed_events(self.manager)), {self.event})
        self.assertEqual(set(managed_events(self.admin)), {self.event, foreign})
        self.assertEqual(managed_events(self.participant).count(), 0)

    def test_manager_cannot_see_another_managers_money(self):
        foreign = self.make_event(title='Foreign', created_by=self.manager2, budget=D('5000'))
        theirs = self.make_expense(event=foreign, title='Secret invoice', created_by=self.manager2)
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('finance_event', args=[foreign.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('finance_allocations', args=[foreign.pk])).status_code, 404)
        self.assertNotContains(self.client.get(reverse('expense_list')), 'Secret invoice')
        self.assertNotContains(self.client.get(reverse('finance_overview')), 'Foreign')
        self.assertEqual(self.client.post(reverse('expense_status', args=[theirs.pk]), {'action': 'approve'}).status_code, 404)
        self.assertEqual(self.client.get(reverse('expense_update', args=[theirs.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse('expense_delete', args=[theirs.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('expense_receipt', args=[theirs.pk])).status_code, 404)
        theirs.refresh_from_db()
        self.assertEqual(theirs.status, 'pending')

    def test_super_admin_sees_everything(self):
        foreign = self.make_event(title='Foreign', created_by=self.manager2)
        self.make_expense(event=foreign, title='Other invoice', created_by=self.manager2)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse('expense_list')), 'Other invoice')
        self.assertEqual(self.client.get(reverse('finance_event', args=[foreign.pk])).status_code, 200)


class ExpenseCrudTests(FinanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)

    def test_pages_load(self):
        e = self.make_expense()
        for url in (reverse('finance_overview'), reverse('finance_event', args=[self.event.pk]), reverse('expense_list'),
                    reverse('expense_create'), reverse('expense_create') + f'?event={self.event.pk}',
                    reverse('expense_update', args=[e.pk]), reverse('expense_delete', args=[e.pk]),
                    reverse('finance_allocations', args=[self.event.pk])):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_create_expense_starts_pending(self):
        resp = self.client.post(reverse('expense_create'), self.expense_payload())
        e = Expense.objects.get()
        self.assertRedirects(resp, reverse('finance_event', args=[self.event.pk]))
        self.assertEqual((e.status, e.created_by, e.amount), ('pending', self.manager, D('25000.50')))

    def test_status_cannot_be_chosen_in_the_form(self):
        self.client.post(reverse('expense_create'), self.expense_payload(status='paid', approved_by=self.admin.pk))
        e = Expense.objects.get()
        self.assertEqual((e.status, e.approved_by), ('pending', None))

    def test_only_own_events_can_be_chosen(self):
        foreign = self.make_event(title='Foreign', created_by=self.manager2)
        resp = self.client.post(reverse('expense_create'), self.expense_payload(event=foreign.pk))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(Expense.objects.count(), 0)

    def test_amount_rules(self):
        for bad in ('0', '-5', '12.345', 'abc', ''):
            resp = self.client.post(reverse('expense_create'), self.expense_payload(amount=bad))
            self.assertEqual(resp.status_code, 200, bad)
        self.assertEqual(Expense.objects.count(), 0)

    def test_blocked_vendor_is_rejected(self):
        vendor = self.make_vendor('Shady Deals', status='blocked')
        resp = self.client.post(reverse('expense_create'), self.expense_payload(vendor=vendor.pk))
        self.assertContains(resp, 'Do not use')
        self.assertEqual(Expense.objects.count(), 0)

    def test_expense_with_vendor(self):
        vendor = self.make_vendor()
        self.client.post(reverse('expense_create'), self.expense_payload(vendor=vendor.pk))
        self.assertEqual(Expense.objects.get().vendor, vendor)

    def test_receipt_upload_uses_a_random_name(self):
        self.client.post(reverse('expense_create'), self.expense_payload(receipt=self.pdf('My Bill.PDF')))
        e = Expense.objects.get()
        self.assertTrue(e.receipt.name.startswith('receipts/'))
        self.assertTrue(e.receipt.name.endswith('.pdf'))
        self.assertNotIn('Bill', e.receipt.name)
        self.assertTrue(os.path.exists(e.receipt.path))

    def test_bad_receipt_types_and_sizes_are_rejected(self):
        bad_type = SimpleUploadedFile('virus.exe', b'MZ...', content_type='application/octet-stream')
        self.assertEqual(self.client.post(reverse('expense_create'), self.expense_payload(receipt=bad_type)).status_code, 200)
        too_big = self.pdf('big.pdf', size=5 * 1024 * 1024 + 1)
        resp = self.client.post(reverse('expense_create'), self.expense_payload(receipt=too_big))
        self.assertContains(resp, 'smaller than 5 MB')
        self.assertEqual(Expense.objects.count(), 0)

    def test_edit_pending_expense(self):
        e = self.make_expense()
        resp = self.client.post(reverse('expense_update', args=[e.pk]), self.expense_payload(title='Renamed', amount='999'))
        self.assertRedirects(resp, reverse('finance_event', args=[self.event.pk]))
        e.refresh_from_db()
        self.assertEqual((e.title, e.amount), ('Renamed', D('999')))

    def test_approved_and_paid_expenses_are_locked(self):
        for status in ('approved', 'paid'):
            e = self.make_expense(status=status)
            self.assertRedirects(self.client.get(reverse('expense_update', args=[e.pk])), reverse('expense_list'))
            self.client.post(reverse('expense_update', args=[e.pk]), self.expense_payload(title='Sneaky', amount='1'))
            e.refresh_from_db()
            self.assertEqual((e.title, e.amount), ('Stage rental', D('10000')))
            self.assertRedirects(self.client.get(reverse('expense_delete', args=[e.pk])), reverse('expense_list'))
            self.client.post(reverse('expense_delete', args=[e.pk]))
            self.assertTrue(Expense.objects.filter(pk=e.pk).exists())

    def test_delete_pending_removes_the_receipt_file(self):
        self.client.post(reverse('expense_create'), self.expense_payload(receipt=self.pdf()))
        e = Expense.objects.get()
        path = e.receipt.path
        self.assertTrue(os.path.exists(path))
        self.assertRedirects(self.client.post(reverse('expense_delete', args=[e.pk])), reverse('expense_list'))
        self.assertFalse(Expense.objects.exists())
        self.assertFalse(os.path.exists(path))

    def test_rejected_expense_can_be_edited(self):
        e = self.make_expense(status='rejected')
        self.client.post(reverse('expense_update', args=[e.pk]), self.expense_payload(title='Fixed'))
        e.refresh_from_db()
        self.assertEqual(e.title, 'Fixed')


class StatusViewTests(FinanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)
        self.url = lambda e: reverse('expense_status', args=[e.pk])

    def test_approve_then_pay(self):
        e = self.make_expense()
        self.client.post(self.url(e), {'action': 'approve'})
        e.refresh_from_db()
        self.assertEqual(e.status, 'approved')
        resp = self.client.post(self.url(e), {'action': 'pay'}, follow=True)
        e.refresh_from_db()
        self.assertEqual(e.status, 'paid')
        self.assertContains(resp, 'is now paid')

    def test_over_budget_approval_shows_an_error_for_managers(self):
        self.make_expense(amount=D('95000'), status='approved')
        e = self.make_expense(title='Extra', amount=D('10000'))
        resp = self.client.post(self.url(e), {'action': 'approve'}, follow=True)
        self.assertContains(resp, 'over budget')
        e.refresh_from_db()
        self.assertEqual(e.status, 'pending')

    def test_admin_can_override_the_budget(self):
        self.make_expense(amount=D('95000'), status='approved')
        e = self.make_expense(title='Extra', amount=D('10000'))
        self.client.force_login(self.admin)
        self.client.post(self.url(e), {'action': 'approve'})
        e.refresh_from_db()
        self.assertEqual(e.status, 'approved')

    def test_get_is_not_allowed(self):
        self.assertEqual(self.client.get(self.url(self.make_expense())).status_code, 405)

    def test_redirects_back_only_to_this_site(self):
        e = self.make_expense()
        resp = self.client.post(self.url(e), {'action': 'reject', 'next': reverse('finance_overview')})
        self.assertRedirects(resp, reverse('finance_overview'))
        e2 = self.make_expense(title='Second')
        resp = self.client.post(self.url(e2), {'action': 'reject', 'next': 'https://evil.example/steal'})
        self.assertRedirects(resp, reverse('expense_list'))

    def test_invalid_transition_is_refused(self):
        e = self.make_expense(status='paid')
        resp = self.client.post(self.url(e), {'action': 'reject'}, follow=True)
        e.refresh_from_db()
        self.assertEqual(e.status, 'paid')
        self.assertContains(resp, 'cannot be changed')


class AllocationTests(FinanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)
        self.url = reverse('finance_allocations', args=[self.event.pk])

    def test_save_plan(self):
        resp = self.client.post(self.url, {'cat_venue': '40000', 'cat_catering': '30000.50'})
        self.assertRedirects(resp, reverse('finance_event', args=[self.event.pk]))
        self.assertEqual(dict(BudgetAllocation.objects.values_list('category', 'amount')),
                         {'venue': D('40000'), 'catering': D('30000.50')})

    def test_plan_cannot_exceed_the_event_budget(self):
        resp = self.client.post(self.url, {'cat_venue': '70000', 'cat_catering': '40000'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'more than the event budget')
        self.assertEqual(BudgetAllocation.objects.count(), 0)

    def test_blank_clears_a_category_and_updates_others(self):
        BudgetAllocation.objects.create(event=self.event, category='venue', amount=D('10000'))
        BudgetAllocation.objects.create(event=self.event, category='av', amount=D('5000'))
        self.client.post(self.url, {'cat_venue': '', 'cat_av': '8000'})
        self.assertEqual(dict(BudgetAllocation.objects.values_list('category', 'amount')), {'av': D('8000')})

    def test_form_shows_existing_values(self):
        BudgetAllocation.objects.create(event=self.event, category='venue', amount=D('12000'))
        self.assertContains(self.client.get(self.url), '12000')

    def test_negative_amount_rejected(self):
        self.assertEqual(self.client.post(self.url, {'cat_venue': '-5'}).status_code, 200)
        self.assertEqual(BudgetAllocation.objects.count(), 0)


class ExpenseListTests(FinanceTestCase):
    def setUp(self):
        super().setUp()
        self.vendor = self.make_vendor()
        today = timezone.localdate()
        self.a = self.make_expense(title='Stage rental', category='av', amount=D('50000'), status='paid',
                                   vendor=self.vendor, expense_date=today - timedelta(days=10), invoice_number='AV-77')
        self.b = self.make_expense(title='Lunch', category='catering', amount=D('20000'), status='pending',
                                   expense_date=today - timedelta(days=2))
        self.c = self.make_expense(title='Rejected claim', category='other', amount=D('9999'), status='rejected',
                                   expense_date=today)
        self.client.force_login(self.manager)

    def titles(self, **params):
        resp = self.client.get(reverse('expense_list'), params)
        self.assertEqual(resp.status_code, 200)
        return [e.title for e in resp.context['expenses']]

    def test_default_order_is_newest_first(self):
        self.assertEqual(self.titles(), ['Rejected claim', 'Lunch', 'Stage rental'])

    def test_search(self):
        self.assertEqual(self.titles(q='lunch'), ['Lunch'])
        self.assertEqual(self.titles(q='AV-77'), ['Stage rental'])
        self.assertEqual(self.titles(q='stagecraft'), ['Stage rental'])      # by vendor name

    def test_filters(self):
        self.assertEqual(self.titles(status='pending'), ['Lunch'])
        self.assertEqual(self.titles(category='av'), ['Stage rental'])
        self.assertEqual(self.titles(vendor=self.vendor.pk), ['Stage rental'])
        self.assertEqual(self.titles(event=self.event.pk), ['Rejected claim', 'Lunch', 'Stage rental'])

    def test_date_range(self):
        today = timezone.localdate()
        self.assertEqual(self.titles(date_from=(today - timedelta(days=3)).isoformat()), ['Rejected claim', 'Lunch'])
        self.assertEqual(self.titles(date_to=(today - timedelta(days=5)).isoformat()), ['Stage rental'])

    def test_sorting_by_amount(self):
        self.assertEqual(self.titles(sort='amount_desc'), ['Stage rental', 'Lunch', 'Rejected claim'])
        self.assertEqual(self.titles(sort='amount_asc'), ['Rejected claim', 'Lunch', 'Stage rental'])

    def test_total_ignores_rejected_expenses(self):
        resp = self.client.get(reverse('expense_list'))
        self.assertEqual(resp.context['filtered_total'], D('70000'))

    def test_bad_filter_values_do_not_crash(self):
        resp = self.client.get(reverse('expense_list'), {'date_from': 'nope', 'event': '9999', 'sort': 'x'})
        self.assertEqual(resp.status_code, 200)

    def test_pagination_keeps_the_filters(self):
        for i in range(16):
            self.make_expense(title=f'Bulk {i:02d}', category='decor')
        resp = self.client.get(reverse('expense_list'), {'category': 'decor'})
        self.assertEqual(len(resp.context['expenses']), 15)
        self.assertContains(resp, 'href="?category=decor&page=2"')
        self.assertEqual(len(self.client.get(reverse('expense_list'), {'category': 'decor', 'page': 2}).context['expenses']), 1)

    def test_action_buttons_only_for_managed_events(self):
        resp = self.client.get(reverse('expense_list'))
        self.assertTrue(all(e.can_act for e in resp.context['expenses']))
        self.assertContains(resp, reverse('expense_status', args=[self.b.pk]))


class ExportTests(FinanceTestCase):
    def rows(self, **params):
        resp = self.client.get(reverse('expense_export'), params)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('text/csv', resp['Content-Type'])
        self.assertIn('attachment', resp['Content-Disposition'])
        return list(csv.reader(io.StringIO(resp.content.decode('utf-8-sig'))))

    def test_export_contains_the_expenses(self):
        self.make_expense(title='Stage rental', amount=D('12345.5'), status='paid')
        self.client.force_login(self.manager)
        rows = self.rows()
        self.assertEqual(rows[0][:4], ['ID', 'Date', 'Event', 'Title'])
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[1][3], rows[1][6], rows[1][7]), ('Stage rental', '12345.50', 'Paid'))

    def test_export_respects_filters_and_scope(self):
        self.make_expense(title='Mine')
        foreign = self.make_event(title='Foreign', created_by=self.manager2)
        self.make_expense(event=foreign, title='Theirs', created_by=self.manager2)
        self.make_expense(title='Pending thing', status='pending', category='decor')
        self.client.force_login(self.manager)
        titles = {r[3] for r in self.rows()[1:]}
        self.assertEqual(titles, {'Mine', 'Pending thing'})
        self.assertEqual({r[3] for r in self.rows(category='decor')[1:]}, {'Pending thing'})
        self.client.force_login(self.admin)
        self.assertIn('Theirs', {r[3] for r in self.rows()[1:]})

    def test_formula_injection_is_neutralised(self):
        self.make_expense(title='=HYPERLINK("http://evil.example","click")', invoice_number='+1234')
        self.client.force_login(self.manager)
        row = self.rows()[1]
        self.assertTrue(row[3].startswith("'="))
        self.assertTrue(row[9].startswith("'+"))

    def test_participants_cannot_export(self):
        self.client.force_login(self.participant)
        self.assertEqual(self.client.get(reverse('expense_export')).status_code, 403)


class ReceiptTests(FinanceTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)
        self.client.post(reverse('expense_create'), self.expense_payload(receipt=self.pdf()))
        self.expense = Expense.objects.get()

    def test_owner_can_open_the_receipt(self):
        resp = self.client.get(reverse('expense_receipt', args=[self.expense.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertIn('no-store', resp['Cache-Control'])
        self.assertEqual(resp['X-Content-Type-Options'], 'nosniff')
        self.assertEqual(b''.join(resp.streaming_content), b'%PDF-1.4 receipt')

    def test_other_manager_and_anonymous_cannot(self):
        url = reverse('expense_receipt', args=[self.expense.pk])
        self.client.force_login(self.manager2)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_expense_without_receipt_is_404(self):
        other = self.make_expense(title='No receipt')
        self.assertEqual(self.client.get(reverse('expense_receipt', args=[other.pk])).status_code, 404)

    def test_missing_file_is_404_not_500(self):
        os.remove(self.expense.receipt.path)
        self.assertEqual(self.client.get(reverse('expense_receipt', args=[self.expense.pk])).status_code, 404)

    def test_receipt_path_is_random_and_keeps_the_extension(self):
        a, b = receipt_path(None, 'x.PNG'), receipt_path(None, 'x.PNG')
        self.assertNotEqual(a, b)
        self.assertTrue(a.endswith('.png') and a.startswith('receipts/'))


class OverviewAndDashboardTests(FinanceTestCase):
    def test_overview_totals_come_from_the_database(self):
        self.make_expense(amount=D('30000'), status='paid')
        self.make_expense(amount=D('15000'), status='pending')
        other = self.make_event(title='Second', budget=D('50000'))
        self.make_expense(event=other, amount=D('60000'), status='approved')
        self.client.force_login(self.manager)
        ctx = self.client.get(reverse('finance_overview')).context
        self.assertEqual((ctx['total_budget'], ctx['total_spent'], ctx['pending_total'], ctx['remaining']),
                         (D('150000'), D('90000'), D('15000'), D('60000')))
        self.assertEqual([r['event'].title for r in ctx['alerts']], ['Second'])      # 120% used

    def test_overview_for_an_empty_system(self):
        self.event.budget = D('0')
        self.event.save()
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse('finance_overview')).status_code, 200)

    def test_event_budget_page_shows_alerts(self):
        self.make_expense(amount=D('130000'), status='paid')
        self.client.force_login(self.manager)
        resp = self.client.get(reverse('finance_event', args=[self.event.pk]))
        self.assertContains(resp, 'over budget')
        self.assertEqual(resp.context['chart_data']['budget'], 100000.0)

    def test_dashboard_shows_spent_for_the_managers_own_events(self):
        self.make_expense(amount=D('40000'), status='paid')
        foreign = self.make_event(title='Foreign', created_by=self.manager2, budget=D('70000'))
        self.make_expense(event=foreign, amount=D('9000'), status='paid', created_by=self.manager2)
        self.client.force_login(self.manager)
        ctx = self.client.get(reverse('dashboard')).context
        self.assertEqual((ctx['total_budget'], ctx['total_spent']), (D('100000'), D('40000')))
        self.client.force_login(self.admin)
        ctx = self.client.get(reverse('dashboard')).context
        self.assertEqual((ctx['total_budget'], ctx['total_spent']), (D('170000'), D('49000')))

    def test_event_page_links_to_the_budget_for_owners_only(self):
        url = reverse('finance_event', args=[self.event.pk])
        self.client.force_login(self.manager)
        self.assertContains(self.client.get(self.event.get_absolute_url()), url)
        self.client.force_login(self.participant)
        self.assertNotContains(self.client.get(self.event.get_absolute_url()), url)

    def test_deleting_an_event_removes_its_money_records(self):
        self.make_expense()
        BudgetAllocation.objects.create(event=self.event, category='av', amount=D('1000'))
        self.event.delete()
        self.assertEqual((Expense.objects.count(), BudgetAllocation.objects.count()), (0, 0))
