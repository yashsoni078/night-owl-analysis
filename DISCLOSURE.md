# Dashboard disclosure inventory

This is a local candidate only. It has not been published or deployed. `index.html` is byte-identical to the current `outputs/night_owl_dashboard.html` and is self-contained: it embeds the data needed for all filters, whether or not those data are visible in the current view.

The embedded dataset contains daily aggregates by city, store ID, hour band and experiment group; order counts, GMV, discounts, refunds, revenue, rider and packaging costs, direct margin and on-time counts; store-night counts, base margin and fixed cost; assignment counts by city and group; and repeat-customer numerator/denominator rollups across filter combinations. It does not embed the raw customer or order IDs or the SQLite database. The embedded data include 2,118 daily aggregate cells with one order, and repeat counts add another disclosure surface, so combining these values with other information could expose individual transactions. It also reveals commercially sensitive financial results.

Before any public deployment, the data owner must approve the exact data and destination, and assess whether small-cell suppression or coarser aggregation is needed. Hiding filters or visible table rows does not remove embedded data from the HTML. The adjacent analysis `SHARING_REVIEW.md` inventories the rest of the files.
