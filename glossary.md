# Business glossary (plain-text golden layer)

Definitions the company uses. Apply them whenever a question uses these terms.

- **Revenue**: sum of `order_items.sale_price` for items whose status is not Cancelled and not Returned.
- **Customer**: any row in `users`, whether or not they have ordered.
- **Repeat customer rate**: among users with at least one order that is not Cancelled, the share with two or more orders that are not Cancelled. Report as a percentage.
- **Return rate**: returned items divided by all items that are not Cancelled, using `order_items.status = 'Returned'`. Report as a percentage.
- **Traffic source** (of an order): the `users.traffic_source` of the user who placed it, meaning where they signed up.
- **Last month**: the previous full calendar month, by order date (`created_at`), in UTC.
