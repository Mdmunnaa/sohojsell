<!-- meta
title: Steadfast Courier Booking — How to Book a Parcel (Pathao, RedX Too)
description: What Steadfast booking is and how to do it: open a merchant account, book a parcel, delivery and COD charges, getting paid, and one-click booking from your orders.
-->
# Steadfast Courier Booking — How to Book a Parcel, Step by Step

If you sell online in Bangladesh, a big part of the day goes into booking parcels — typing every order's name, phone, address and amount into the courier's panel again. This guide explains what "Steadfast booking" means, how to open a merchant account with Steadfast, Pathao or RedX, how the charges work, and how to book a parcel straight from your orders with one click instead of typing.

## What is Steadfast booking?

"Booking" a parcel means giving the courier the details of one delivery — the customer's name, phone number and address, and how much cash to collect — so a rider can pick it up from you and deliver it. Steadfast Courier is one of the most used couriers for online sellers in Bangladesh. You book through a Steadfast merchant account: either by typing each parcel into the merchant panel, or automatically from your own software through Steadfast's API.

## Three ways to send a parcel

1. **Drop it at the hub yourself:** take the parcel to the courier's office. Fine for one or two parcels a day, slow beyond that.
2. **Book in the merchant panel, then pickup:** type each parcel into the courier's website or app and a rider collects it. Most sellers work this way today.
3. **One click from your own software (API):** confirm the order, pick the courier, and the details go to the courier by themselves; the tracking code is saved on the order. No typing mistakes, no time spent.

## Opening a merchant account

All three couriers let you open a merchant account for free:

- **Steadfast:** register as a merchant at steadfast.com.bd.
- **Pathao:** register at merchant.pathao.com/register.
- **RedX:** merchant sign-up on the RedX website.

You usually need your name, mobile number, business or page name, pickup address and how you want to be paid (bKash, Nagad or a bank account). Once the account is active you can book your first parcel.

> **Tip:** Keep accounts with two couriers. If one is slow in an area or misses a pickup, you can send with the other.

## How the charges work

- **Delivery charge:** by area (inside Dhaka, Dhaka suburbs, outside Dhaka) and weight. Rates change from time to time — check the latest rates in your merchant panel and set your website's delivery charge to match.
- **COD charge:** the courier keeps a percentage for collecting cash on delivery. For example, Steadfast's terms take 1% of the collected amount, excluding the delivery charge.
- **Returned or cancelled parcels:** under Steadfast's terms, you pay the delivery charge for every parcel handed over — delivered or cancelled — but there is no separate return charge. Check the other couriers' terms for their rules.

So every fake order costs you one delivery charge. How to cut them down: [8 ways to reduce fake orders](/blog/fake-order-komanor-upay/) (in Bangla).

## How you get paid

The courier collects the money from the customer, keeps its charges and sends you the rest. Under Steadfast's terms you can be paid to a bank account, bKash, Nagad or Rocket, and you request a payout from the merchant panel. Check each courier's panel for how often payouts happen.

## One-click booking from your orders (in SellPunch)

SellPunch connects directly to all three couriers, each tested on a real merchant account. You enter your keys once:

| Courier | Where to find the keys | What to enter in SellPunch |
|---|---|---|
| Steadfast | Merchant panel → API page | API Key and Secret Key |
| Pathao | merchant.pathao.com → Developer API page | Client ID, Client Secret, your Pathao login email and password (once), then pick the store |
| RedX | Merchant panel → API page → Request token | API Access Token |

Then, for each order:

1. Call the customer and **confirm** the order.
2. Press the truck button next to the order and pick the courier.
3. **Book the parcel** — name, phone, address and the amount to collect all go to the courier by themselves. The tracking code is saved on the order, and the customer can get an SMS with a tracking link.

If the customer already paid the delivery charge online, the courier only collects the rest — worked out for you. With Steadfast's webhook set up, the order also updates by itself when the parcel is delivered or returned, and returned items go back into stock.

Full steps: [courier guide](/guide/courier/) (in Bangla) · Feature details: [courier booking](/en/features/courier-integration/).

[[cta]]

## Which courier should you choose?

There is no single "best courier" — it depends on your area and your customers. Look at:

- **Pickup:** do they come to your address regularly?
- **Coverage where your customers are:** how many days to reach most of them?
- **Payout speed:** how soon the collected cash reaches you.
- **Return rules and charges.**
- **Support:** how quickly they answer when something goes wrong.

Start by sending with two couriers for a few weeks and see which one delivers more parcels successfully. SellPunch's courier page shows every parcel's status — on the way, delivered, returned — in one place.

## Frequently asked questions

### What do I need to book a parcel with Steadfast?

A Steadfast merchant account. With it you can book by hand in the merchant panel, or put the API Key and Secret Key from the panel's API page into SellPunch and book with one click from the order.

### Does connecting a courier in SellPunch cost extra?

No. Courier connection is in every plan and in the 30-day free trial. Delivery and COD charges are billed by the courier straight to your merchant account — SellPunch takes nothing in between.

### Can I use Steadfast, Pathao and RedX together?

Yes. Keep all three connected and choose the courier each time you send a parcel.

### What happens when a parcel is returned?

The courier charges the delivery fee under its rules. In SellPunch, when an order is marked "returned", the items go back into stock and the sale is removed from your totals.

### How does the customer know where the parcel is?

Once the parcel is booked, the customer can get an SMS with a tracking link (if automatic SMS is on in the SMS panel). That cuts down the "when will my parcel arrive?" calls a lot.
