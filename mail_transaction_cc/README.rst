==================================
Correos en copia en transacciones
==================================

Sends the emails of certain transactions with internal addresses in
**visible copy (Cc)** for the customer or vendor, plus an optional
**hidden copy (Bcc)**.

Odoo sends one individual email per recipient partner, so adding
partners or followers never produces a real "Cc" header. This module
puts the copies in the *same* email the customer or vendor receives:
``To: customer`` and ``Cc: internal addresses`` in the real email
header, and the Bcc addresses in the SMTP envelope only (never visible
in the headers).

Supported transactions:

* **Customer invoice**: customer invoices and credit notes (debit notes
  included).
* **Receipt**: customer payments, in any direction (customer refunds
  included). Internal transfers are excluded.
* **Payment order**: vendor payments, in any direction (vendor refunds
  included). Internal transfers are excluded.
* **Quotation / sales order**: quotations and confirmed sales orders.
* **Request for quotation / purchase order**: requests for quotation
  and confirmed purchase orders (not vendor bills).

* **Customer communication** / **Vendor communication**: messages sent
  from the chatter of a customer or vendor contact (or of one of its
  contact persons), e.g. a direct email to a customer. A contact both
  customer and vendor gets both. Internal notes, like payment follow-ups,
  never get copies.

Sales and Purchase types become available automatically as soon as the
application is installed, without updating this module; this module
depends on neither of them.

It only depends on ``account`` and ``mail``, and works with or without
Adhoc's receiptbooks installed (their automatic receipt email is a
document sending too).

This version of the module is for Odoo 20.0.

**Table of contents**

.. contents::
   :local:

Configuration
=============

Go to **Accounting ‣ Configuration ‣ Accounting ‣ Email copies** (only
for *Accounting / Administrator* users) and create one rule per need:

* **Transaction type**: customer invoice, receipt, payment order,
  quotation / sales order, request for quotation / purchase order,
  customer communication or vendor communication (only types whose
  application is installed are offered).
* **Company**: the rule applies to documents of this company, whatever
  the company the sending user is working in.
* **Scope**:

  * *All communication* (default): document sending, messages sent to
    the customer or vendor from the record's chatter, and forwarding of
    incoming emails.
  * *Document sending only*: the sending wizards (single and batch),
    background sending, and automatic reminders of the document (e.g.
    the sales order confirmation email or the purchase receipt
    reminder).

  Customer and vendor communication have no document of their own, so
  their scope is always *All communication* and the field is hidden.

* **Additional condition**: optional domain on the transaction (e.g. a
  journal or an amount). Leave it empty to apply the rule to every
  record of the type.
* **Visible copy (Cc)**: free emails (separated by commas or
  semicolons), users, groups (members resolved when the email is sent),
  and **Include the responsible** (salesperson of the invoice, of the
  sales order or of the customer; creator of the payment; buyer of the
  purchase order or of the vendor, when Purchase is installed).
* **Hidden copy (Bcc)**: free emails, users and groups.

A rule needs at least one recipient. When a document matches several
rules, all their addresses are merged.

Usage
=====

Once a rule exists, the copies are added automatically.

**In the sending wizards.** The invoice sending wizard and the email
composer of receipts, payment orders, quotations / sales orders and
purchases show two fields under "To":

* **Cc** and **Bcc**, filled in with the addresses of the matching rules
  (without the ones already in "To");
* both are editable for that sending only: addresses can be added,
  removed, or the field emptied so no copy is sent, even when no rule
  applies. Several addresses are separated by commas. The next sending
  starts again from the rules;
* typing ``@`` followed by a few letters lists the internal users whose
  name, login or email contains them, like the mentions of the chatter;
  picking one (click or Enter) adds the user's email;
* a mention typed in full without picking from the list (``@alan`` for
  *Alan Pérez*: login, name part of the email or a word of the name,
  accents and case ignored) is replaced by the user's email when
  leaving the field. When no user, or several users, match,
  a warning is shown and the mention stays as typed: the email cannot be
  sent until it is corrected. When several users match, those of the
  document's company take precedence.

**In the chatter's "Send message" box.** On a transaction or on a
customer / vendor contact, the box shows **Cc** and **Bcc** lines under
"To", filled in with the *All communication* rules and editable for that
message only, like in the wizards.

Emails sent without a wizard or the chatter box (background sending,
automatic confirmations and reminders) use the rules directly. Only
internal users can change the copies: values coming from portal users
or guests are ignored.

**Outgoing emails.** When a document is sent (invoice sending wizard,
receipt / quotation / purchase order email, background sending,
automatic confirmation emails and reminders), or,
with the *All communication* scope, when a message is sent to the
customer or vendor from the chatter:

* the customer or vendor receives a single email with the rule's
  addresses in ``Cc``, and the ``Bcc`` addresses receive it without
  appearing anywhere;
* addresses already in ``To`` are removed from Cc / Bcc, and an address
  both in Cc and Bcc stays in Cc only;
* internal users in Cc / Bcc who also follow the record receive only
  that copy, not a second notification;
* the Cc addresses show in the message's delivery information (envelope
  icon) in the chatter; the Bcc addresses do not.

Copies are never added to internal notes, automatic messages (tracking,
status changes, payment registered), messages without an external
recipient, nor to messages of any other model (contacts, manual journal
entries...) even when they attach the transaction's PDF. An invoice
opened from *Accounting ‣ Journal Entries* is the same record, so it is
covered.

**Incoming emails** (*All communication* scope only). When an email
reaches the chatter of a transaction (a reply to its reply-to), it is
forwarded to the rule's Cc and Bcc addresses, whatever the sender.
Addresses that already received the original email are skipped, Bcc
addresses are never exposed (when there is no Cc, each Bcc address
receives its own email), and replying to the forward goes back to the
record's chatter.

Rules are resolved as superuser: users without access to the rules still
send with the copies. A rule with an invalid condition is ignored (and
logged) instead of blocking the sending; archived users or users without
an email are skipped and logged.

Bug Tracker
===========

Bugs are tracked on
`GitHub Issues <https://github.com/devzinapsia/account-financial-tools/issues>`_.
In case of trouble, please check there if your issue has already been
reported.

Credits
=======

Authors
-------

* Zinapsia

Maintainers
-----------

This module is maintained by Zinapsia.

This module is part of the
`account-financial-tools <https://github.com/devzinapsia/account-financial-tools>`_
project.
