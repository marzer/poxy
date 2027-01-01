/* ---- theme ------------------------------------------------------------------------------------------------------- */

const poxy_theme_key = 'poxy-theme-choice';
let poxy_default_theme = 'dark';

function get_system_theme()
{
	return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}

function get_default_theme()
{
	return poxy_default_theme === 'auto' ? get_system_theme() : poxy_default_theme;
}

function get_current_theme()
{
	return document.documentElement.classList.contains('poxy-theme-light') ? 'light' : 'dark';
}

function get_chosen_theme()
{
	try
	{
		return localStorage.getItem(poxy_theme_key);
	}
	catch (e) // storage is blocked
	{
		return null;
	}
}

function apply_theme(theme)
{
	if (theme === get_current_theme())
		return;

	const root = document.documentElement;
	root.classList.toggle('poxy-theme-light', theme === 'light');
	root.classList.toggle('poxy-theme-dark', theme !== 'light');

	const meta = document.querySelector('meta[name="theme-color"]');
	if (meta)
		meta.content = getComputedStyle(root).backgroundColor;
}

function set_theme(theme)
{
	apply_theme(theme);
	try
	{
		// a visitor who goes back to the default follows it again
		if (theme === get_default_theme())
			localStorage.removeItem(poxy_theme_key);
		else
			localStorage.setItem(poxy_theme_key, theme);
	}
	catch (e) {}
}

function toggle_theme()
{
	set_theme(get_current_theme() === 'light' ? 'dark' : 'light');
}

function initialize_theme(default_theme)
{
	const update = function() { apply_theme(get_chosen_theme() || get_default_theme()); };

	document.documentElement.classList.add('poxy-js');
	poxy_default_theme = default_theme;
	update();

	window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', update);
	window.addEventListener('storage', update);
	window.addEventListener('pageshow', update); // the back button can restore a page with the old theme
	window.addEventListener('beforeprint', function() { apply_theme('light'); });
	window.addEventListener('afterprint', update);
}

/* ---- redirects --------------------------------------------------------------------------------------------------- */

function redirect_old_anchors(targets)
{
	const redirect = function()
	{
		const anchor = window.location.hash.slice(1);
		if (Object.hasOwn(targets, anchor))
			window.location.replace(targets[anchor]);
	};
	redirect();
	window.addEventListener('hashchange', redirect);
}

/* ---- helpers ----------------------------------------------------------------------------------------------------- */

function make_element(tag, attributes, ...children)
{
	const element = document.createElement(tag);
	for (const [name, value] of Object.entries(attributes || {}))
		element.setAttribute(name, value);
	element.append(...children);
	return element;
}

function get_page_name()
{
	const name = decodeURIComponent(window.location.pathname.split('/').pop()) || 'index.html';
	return /\.html?$/.test(name) ? name : name + '.html'; // some hosts remove the extension
}

/* ---- sidebar ----------------------------------------------------------------------------------------------------- */

function install_sidebar()
{
	const sidebar = document.getElementById('poxy-sidebar');
	const sections = typeof poxy_navigation === 'undefined' ? [] : poxy_navigation;
	if (!sidebar || !sections.length)
		return;

	const root = document.documentElement;
	const page = get_page_name();
	const state_key = 'poxy-sidebar:' + window.location.pathname.replace(/[^/]*$/, '');
	const expanded = new Set();
	let state = {};

	try
	{
		state = JSON.parse(sessionStorage.getItem(state_key)) || {};
	}
	catch (e) {}
	const toggled = new Map(state.toggled); // the choices of the reader: href -> is expanded

	function set_expanded(href, is_expanded)
	{
		is_expanded ? expanded.add(href) : expanded.delete(href);
	}

	function expand_parents_of_page(nodes)
	{
		return nodes.some(function([kind, name, href, children])
		{
			const has_page = expand_parents_of_page(children);
			if (has_page)
				expanded.add(href);
			return has_page || href === page;
		});
	}

	function make_node([kind, name, href, children])
	{
		const link = make_element('a', {href: href, title: name});
		if (kind && kind !== 'module')
			link.append(make_element('span', {'class': 'poxy-kind', 'data-kind': kind, 'aria-hidden': 'true'}));
		link.append(make_element('span', {}, name));
		if (href === page)
			link.setAttribute('aria-current', 'page');

		const item = make_element('li', {}, link);
		if (!children.length)
			return item;

		// a big project has thousands of nodes, so a list is not built until it is visible
		let list = null;
		const button = make_element('button', {type: 'button', 'aria-label': 'Members of ' + name});
		const update = function()
		{
			const is_expanded = expanded.has(href);
			if (is_expanded && !list)
				item.append(list = make_list(children));
			if (list)
				list.hidden = !is_expanded;
			button.setAttribute('aria-expanded', is_expanded);
		};
		button.addEventListener('click', function()
		{
			set_expanded(href, !expanded.has(href));
			toggled.set(href, expanded.has(href));
			update();
		});
		item.prepend(button);
		update();
		return item;
	}

	function make_list(nodes)
	{
		return make_element('ul', {}, ...nodes.map(make_node));
	}

	for (const [, , nodes] of sections)
	{
		if (nodes.length === 1)
			expanded.add(nodes[0][2]);
	}
	toggled.forEach(function(is_expanded, href) { set_expanded(href, is_expanded); });

	for (const [title, href, nodes] of sections)
	{
		expand_parents_of_page(nodes);

		const link = make_element('a', {'class': 'poxy-sidebar-title', href: href}, title);
		if (href === page)
			link.setAttribute('aria-current', 'page');
		sidebar.append(link, make_list(nodes));
	}
	sidebar.hidden = false;
	root.classList.add('poxy-has-sidebar');

	const scroll_to_current = function()
	{
		const current = sidebar.querySelector('ul [aria-current]');
		if (!current)
			return;
		const box = sidebar.getBoundingClientRect();
		const link = current.getBoundingClientRect();
		if (link.top < box.top || link.bottom > box.bottom)
			sidebar.scrollTop += link.top - box.top - box.height / 3;
	};

	// the browser has not laid out a closed drawer
	const wide = window.matchMedia('(min-width: 1000px)');
	if (wide.matches)
	{
		if (state.scroll)
			sidebar.scrollTop = state.scroll;
		scroll_to_current();
	}

	window.addEventListener('pagehide', function()
	{
		try
		{
			sessionStorage.setItem(state_key, JSON.stringify({toggled: [...toggled], scroll: sidebar.scrollTop}));
		}
		catch (e) {}
	});

	install_drawer(sidebar, wide, scroll_to_current);
}

// on a narrow screen the sidebar is a drawer, and it also has the links from the navbar
function install_drawer(sidebar, wide, on_open)
{
	const row = document.querySelector('#navigation .m-row');
	if (!row)
		return;

	const button = make_element('button', {
		id: 'poxy-menu-button',
		type: 'button',
		'aria-label': 'Menu',
		'aria-controls': sidebar.id,
		'aria-expanded': 'false'
	});
	const backdrop = make_element('div', {id: 'poxy-backdrop'});

	const links = make_element('ul', {id: 'poxy-drawer-links'});
	document.querySelectorAll('#m-navbar-collapse > .m-row > ol > li').forEach(function(item)
	{
		if (item.querySelector('.m-doc-search-icon'))
			return;
		const copy = item.cloneNode(true);
		copy.querySelectorAll('[id]').forEach(function(element) { element.removeAttribute('id'); });
		copy.className = copy.querySelector('ol') ? 'poxy-drawer-menu' : copy.querySelector('.poxy-icon') ? 'poxy-drawer-icon' : '';
		links.append(copy);
	});
	sidebar.prepend(links);

	function set_open(open)
	{
		if (open === document.documentElement.classList.contains('poxy-drawer-open'))
			return;
		document.documentElement.classList.toggle('poxy-drawer-open', open);
		button.setAttribute('aria-expanded', open);
		document.querySelectorAll('main, body > footer').forEach(function(element) { element.inert = open; });
		if (open)
			on_open();
		else
			button.focus();
	}

	button.addEventListener('click', function() { set_open(button.getAttribute('aria-expanded') !== 'true'); });
	backdrop.addEventListener('click', function() { set_open(false); });
	document.addEventListener('keydown', function(e)
	{
		if (e.key === 'Escape')
			set_open(false);
	});
	wide.addEventListener('change', function() { set_open(false); });
	window.addEventListener('pagehide', function() { set_open(false); }); // the back button can restore the page

	row.prepend(button);
	sidebar.after(backdrop);
}
