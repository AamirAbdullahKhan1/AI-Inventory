# ParcelPoint Functional Requirements

Status: Approved

## Feature: Parcel Booking

FR-01 The Booking Portal must let a customer book a parcel collection for a
chosen date.

Acceptance criteria:

- AC-01.1 Given a valid address, when the customer confirms, then a booking
  reference is shown.
- AC-01.2 Given a date in the past, when the customer confirms, then the
  booking is refused.

FR-02 The Order Service must reject parcels heavier than 30 kg.

FR-03 The Booking Portal should offer saved addresses to returning customers.

FR-04 The Booking Portal may offer a printable label.

If a parcel weighs more than 20 kg, then a heavy-parcel surcharge applies.

## Feature: Payments

FR-05 The Order Service must capture payment through the PayFlex Gateway
before a booking is confirmed. The Order Service authenticates to the PayFlex
Gateway with an API key.

The Booking Portal shows the checkout page. It must not store card numbers.

FR-06 The Booking Portal must not display full card numbers.

## Feature: Tracking

FR-07 The Tracking Service must refresh parcel positions every 15 minutes.

Component C-07 Label Service prints shipping labels for booked parcels.

## Shipping Assistant

FR-08 The Shipping Assistant must hand a conversation to a Support Agent when
the customer asks for a person.

FR-09 Chat transcripts must be retained for 90 days.

## Workflow: Refund approval

1. The customer requests a refund in the Booking Portal.
2. The Shipping Assistant suggests a refund amount.
3. A Support Agent approves or rejects the refund.
   Exception: if the Support Agent does not respond within 24 hours, the
   request is escalated to the Operations Manager.

## Non-functional requirements

NFR-01 The Booking Portal must return booking confirmations with a p95
response time under 2 s.

NFR-02 The Order Service must be available at least 99.9% of the time each
month.

NFR-03 All traffic between components must be encrypted with TLS 1.2 or later.
