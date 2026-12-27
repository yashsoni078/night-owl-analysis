// Offline dashboard regression checks. Run after python run_analysis.py:
// node test_dashboard.cjs
// Reference totals below come from independent queries against the local
// analysis_orders table; the DOM shim executes the actual generated script.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');

const page = fs.readFileSync(path.join(__dirname, 'outputs', 'night_owl_dashboard.html'), 'utf8');
const data = page.match(/<script id="data" type="application\/json">([\s\S]*?)<\/script>/);
const script = page.match(/<\/script><script>([\s\S]*?)<\/script><\/body>/);
assert.ok(data && script, 'Generated dashboard contains data and application script');
const elements = {};
for (const id of ['data', 'city', 'start', 'end', 'week', 'part', 'band', 'group', 'notice', 'cards', 'unit', 'drill']) {
  elements[id] = {
    value: ['city', 'week', 'part', 'band', 'group'].includes(id) ? 'All' : '',
    innerHTML: '', textContent: id === 'data' ? data[1] : '',
    insertAdjacentHTML(_position, value) { this.innerHTML += value; },
    addEventListener() {},
  };
}
const context = vm.createContext({
  document: {getElementById: id => elements[id], querySelectorAll: () => []},
  Date, JSON, Number, Set, Map,
});
vm.runInContext(script[1], context);
const render = () => vm.runInContext('render()', context);
const contains = (id, value) => assert.ok(elements[id].innerHTML.includes(value), `${id} should contain ${value}`);
const drillCount = () => (elements.drill.innerHTML.match(/<tr>/g) || []).length - 1;

// SELECT COUNT(*), SUM(net_gmv) FROM analysis_orders WHERE since_launch=1;
contains('cards', '1,73,726');
contains('cards', '₹9,51,21,024');
// SELECT COUNT(*), SUM(n>=2) FROM (SELECT customer_id, COUNT(*) n
// FROM analysis_orders WHERE since_launch=1 GROUP BY customer_id);
contains('cards', '84.4%');
contains('cards', '31,717 repeat / 37,580 customers');
contains('week', '2026-10-05');
contains('band', 'Night (00:00–03:59)');

// Q8 night-repeat definition over the entire post-launch period.
elements.part.value = 'night';
render();
contains('cards', '85.7%');
contains('cards', '7,687 repeat / 8,968 customers');
elements.part.value = 'All';

// WHERE city='Hyderabad' AND week_start='2026-10-05' AND day_part='night'
elements.city.value = 'Hyderabad';
elements.week.value = '2026-10-05';
elements.part.value = 'night';
elements.band.value = '1';
render();
contains('cards', '>649<');
contains('cards', '₹3,09,186');
// Hyderabad, night, week of Oct 5: 92 customers repeated out of 541.
contains('cards', '17.0%');
contains('cards', '92 repeat / 541 customers');
contains('notice', '₹64,400');
assert.equal(drillCount(), 28);

// Same predicate plus experiment_group='free_delivery'.
elements.group.value = 'free_delivery';
render();
contains('cards', '>361<');
contains('cards', '₹1,68,692');
contains('cards', '18.6%');
contains('cards', '55 repeat / 295 customers');
contains('notice', 'before shared fixed night-store cost');
contains('drill', 'Selected orders');
assert.equal(drillCount(), 28);

// Same city/week, hour_band_sort=2 and no group restriction.
elements.group.value = 'All';
elements.part.value = 'day';
elements.band.value = '2';
render();
contains('cards', '>106<');
contains('cards', '₹65,657');
contains('notice', '₹0');
contains('drill', 'No store-nights match');

// A single IST date intersects with the selected week.
elements.start.value = '2026-10-06';
elements.end.value = '2026-10-06';
elements.part.value = 'night';
elements.band.value = '1';
render();
contains('notice', '₹9,200');
assert.equal(drillCount(), 4);
contains('cards', 'Unavailable for partial/custom dates');

console.log('PASS: dashboard defaults, city, week, hour band, day part, group, dates, repeat rate, fixed cost and store-night drill-down');
