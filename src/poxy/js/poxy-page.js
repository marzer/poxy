/*
	This runs when the page has been parsed. Code that has to run before the first paint is in poxy.js.
*/

/* ---- header ------------------------------------------------------------------------------------------------------ */

// when the title of the page scrolls out of view, it replaces the project name
function install_header_title()
{
	const header = document.querySelector('body > header');
	const brand = document.getElementById('m-navbar-brand');
	const h1 = document.querySelector('main article h1');
	if (!brand || !h1 || get_page_name() === 'index.html')
		return;

	const matches = function(node, selector) { return node instanceof Element && node.matches(selector); };
	const get_text = function(nodes)
	{
		return nodes.map(function(node) { return node.textContent; }).join('').replace(/\s+/g, ' ').trim();
	};

	// the divs are the template parameters and the #include
	const nodes = Array.from(h1.childNodes).filter(function(node) { return !matches(node, 'div, .m-label, .m-thin'); });
	const name_begin = nodes.findIndex(function(node) { return !matches(node, '.m-breadcrumb') && node.textContent.trim(); });
	if (name_begin < 0)
		return;
	const name = get_text(nodes.slice(name_begin));
	const scope = get_text(nodes).slice(0, -name.length);
	const kind = h1.querySelector(':scope > .m-thin');

	const title = make_element('a', {id: 'poxy-header-title', href: '#', title: 'Back to top'},
		make_element('span', {},
			make_element('span', {'class': 'm-breadcrumb'}, scope),
			make_element('span', {}, name, make_element('span', {'class': 'm-thin'}, kind ? kind.textContent : ''))
		)
	);
	const frame = make_element('div', {id: 'poxy-brand', 'class': brand.className}); // the classes of the grid
	brand.removeAttribute('class');
	brand.before(frame);
	frame.append(brand, title);

	Array.from(brand.childNodes).forEach(function(node)
	{
		if (node instanceof Text)
			node.replaceWith(make_element('span', {'class': 'poxy-brand-name'}, node.data));
	});

	const name_range = document.createRange();
	name_range.selectNode(nodes[name_begin]);
	function update()
	{
		const scrolled_past = name_range.getBoundingClientRect().bottom <= header.getBoundingClientRect().bottom;
		frame.classList.toggle('poxy-title-shown', scrolled_past && !brand.matches(':focus-visible'));
	}
	window.addEventListener('scroll', update);
	window.addEventListener('resize', update);
	brand.addEventListener('focus', update);
	brand.addEventListener('blur', update);
	update();
}

/* ---- table of contents ------------------------------------------------------------------------------------------- */

// on a narrow screen the table of contents is above the text, and is collapsed until the reader opens it
function install_collapsible_toc()
{
	const toc = document.getElementById('poxy-toc');
	const heading = toc ? toc.querySelector('h3') : null;
	if (!heading)
		return;

	const button = make_element('button', {type: 'button', 'aria-expanded': 'false'}, ...heading.childNodes);
	heading.append(button);
	button.addEventListener('click', function()
	{
		button.setAttribute('aria-expanded', toc.classList.toggle('poxy-toc-open'));
	});

	// on a wide screen it is always open
	const wide = window.matchMedia('(min-width: 1300px)');
	const update = function()
	{
		button.disabled = wide.matches;
		button.setAttribute('aria-expanded', wide.matches || toc.classList.contains('poxy-toc-open'));
	};
	wide.addEventListener('change', update);
	update();
}

function install_toc_scrollspy()
{
	const toc = document.getElementById('poxy-toc');
	// includes the sections around the member documentation, which are not in the TOC
	const sections = Array.from(document.querySelectorAll('main article section:not(.m-doc-details)'));
	if (!toc || !sections.length)
		return;

	const root = document.documentElement;
	const links = new Map(); // section id -> link in the TOC
	let current = null;
	let jump_scroll_y = null; // scroll position after the last jump to an anchor

	toc.querySelectorAll('a[href^="#"]').forEach(function(link)
	{
		links.set(link.getAttribute('href').slice(1), link);
	});

	// null if no section around the element is in the TOC
	function find_link(element)
	{
		while (element && !links.has(element.id))
			element = element.parentElement;
		return element ? links.get(element.id) : null;
	}

	function scroll_padding()
	{
		return parseFloat(getComputedStyle(root).scrollPaddingTop) || 0;
	}

	function scroll_range()
	{
		return root.scrollHeight - root.clientHeight - 1; // the heights are rounded
	}

	// a jump puts its target at the top of the window, or lower if the page ends first
	function find_jumped_to()
	{
		if (window.scrollY !== jump_scroll_y)
		{
			jump_scroll_y = null;
			return null;
		}
		const target = document.querySelector(':target');
		if (!target)
			return null;
		const offset = target.getBoundingClientRect().top - scroll_padding();
		const stopped_by_page_end = offset > 0 && window.scrollY >= scroll_range();
		return Math.abs(offset) <= 1 || stopped_by_page_end ? find_link(target) : null;
	}

	function find_scrolled_to()
	{
		const tops = sections.map(function(section) { return section.getBoundingClientRect().top; });
		const range = scroll_range();
		const scrolled = Math.max(window.scrollY, 0); // negative while safari bounces at the top
		const remaining = Math.max(range - scrolled, 0);
		const middle = (scroll_padding() + root.clientHeight) / 2;
		let line = middle; // the last section that starts above this is current

		// the first and last sections can't scroll to the middle of the window.
		// the line starts at the first one, and ends at the last one
		if (range > 0)
		{
			const start_shift = Math.max(middle - (tops[0] + scrolled), 0);
			const end_shift = Math.max(tops[tops.length - 1] - remaining - middle, 0);
			// on a short page, both shifts have to fit in the scroll range
			const scale = Math.min(range / (start_shift + end_shift), 1);
			line -= Math.max(start_shift - scrolled / scale, 0);
			line += Math.max(end_shift - remaining / scale, 0);
		}

		for (let i = sections.length; i-- > 0;)
		{
			if (tops[i] <= line + 1)
				return find_link(sections[i]);
		}
		return null;
	}

	// scrollIntoView() can scroll the page too
	function scroll_toc_to_current()
	{
		const toc_box = toc.getBoundingClientRect();
		const link_box = current.getBoundingClientRect();
		const margin = link_box.height * 2;
		if (link_box.top - margin < toc_box.top)
			toc.scrollTop += link_box.top - margin - toc_box.top;
		else if (link_box.bottom + margin > toc_box.bottom)
			toc.scrollTop += link_box.bottom + margin - toc_box.bottom;
	}

	function update()
	{
		const floating = getComputedStyle(toc).position === 'fixed';
		const link = floating ? find_jumped_to() || find_scrolled_to() : null;
		if (link === current)
			return;
		if (current)
			current.removeAttribute('aria-current');
		current = link;
		if (!current)
			return;
		current.setAttribute('aria-current', 'location');

		// the reader may be scrolling the TOC by hand
		if (!toc.matches(':hover'))
			scroll_toc_to_current();
	}

	function update_after_jump()
	{
		jump_scroll_y = window.scrollY;
		update();
	}

	window.addEventListener('scroll', update);
	window.addEventListener('resize', update);
	window.addEventListener('load', update_after_jump);
	window.addEventListener('hashchange', update_after_jump);
	// a link to the current hash causes no hashchange, and the page scrolls after the click event
	document.addEventListener('click', function(e)
	{
		if (e.target.closest('a[href^="#"]'))
			requestAnimationFrame(update_after_jump);
	});
	update_after_jump();
}

/* ---- old anchors ------------------------------------------------------------------------------------------------- */

// changes a link to a hash from doxygen into one to the name of the member
function replace_old_anchor()
{
	const target = document.getElementById(window.location.hash.slice(1));
	if (target && target.classList.contains('poxy-old-anchor'))
		window.location.replace('#' + target.parentElement.id);
}

/* ---- copy buttons ------------------------------------------------------------------------------------------------ */

// navigator.clipboard needs https and, in a frame, a permission
async function copy_text(text)
{
	try
	{
		await navigator.clipboard.writeText(text);
		return;
	}
	catch (e) {}

	const focused = document.activeElement;
	const textarea = make_element('textarea', {readonly: '', style: 'position: fixed; opacity: 0'});
	textarea.value = text;
	document.body.append(textarea);
	textarea.select();
	const copied = document.execCommand('copy');
	textarea.remove();
	focused.focus();
	if (!copied)
		throw new Error('could not copy');
}

function install_copy_buttons()
{
	document.querySelectorAll('main article pre:not(.poxy-impl)').forEach(function(block)
	{
		const button = make_element('button', {type: 'button', 'aria-label': 'Copy', title: 'Copy'});
		button.addEventListener('click', function()
		{
			const text = Array.from(block.childNodes)
				.filter(function(node) { return !(node instanceof Element && node.matches('.poxy-godbolt')); })
				.map(function(node) { return node.textContent; })
				.join('');
			copy_text(text.trimEnd() + '\n').then(function()
			{
				button.classList.add('poxy-copied');
				button.setAttribute('aria-label', 'Copied');
				setTimeout(function()
				{
					button.classList.remove('poxy-copied');
					button.setAttribute('aria-label', 'Copy');
				}, 1500);
			}, console.error);
		});
		block.before(make_element('div', {'class': 'poxy-copy'}, button)); // in the block it would scroll with the code
	});
}

/* ---- symbol previews --------------------------------------------------------------------------------------------- */

const poxy_previews = new Map(); // page name -> Promise of {element id: [signature, brief]}
const poxy_preview_resolvers = new Map();

// each file in poxy/previews calls this
function poxy_add_previews(page, previews)
{
	const resolve = poxy_preview_resolvers.get(page);
	if (resolve)
		resolve(previews);
}

function load_previews(page)
{
	if (!poxy_previews.has(page))
	{
		poxy_previews.set(page, new Promise(function(resolve)
		{
			poxy_preview_resolvers.set(page, resolve);
			// not fetch(), which can't read a local file
			const script = make_element('script', {
				src: 'poxy/previews/' + encodeURIComponent(page.replace(/\.html$/, '')) + '.js'
			});
			script.addEventListener('error', function() { resolve({}); });
			document.head.append(script);
		}));
	}
	return poxy_previews.get(page);
}

// null if the link does not go to a documented symbol on this site
function find_preview(href)
{
	const match = /^([^/?#:]+\.html)?(?:#(.+))?$/.exec(href);
	if (!match || !(match[1] || match[2]))
		return Promise.resolve(null);
	return load_previews(match[1] || get_page_name()).then(function(previews)
	{
		return previews[match[2] || ''] || null;
	});
}

function fill_preview(element, [signature, brief])
{
	element.replaceChildren(make_element('code', {}, signature));
	if (brief)
		element.append(make_element('p', {}, brief));
}

function install_previews()
{
	const article = document.querySelector('main article');
	if (!article)
		return;

	const card = make_element('div', {id: 'poxy-preview', role: 'tooltip', hidden: ''});
	const show_delay = 250; // in milliseconds
	let link = null;
	let timer = null;

	function hide()
	{
		clearTimeout(timer);
		if (link)
			link.removeAttribute('aria-describedby');
		link = null;
		card.hidden = true;
	}

	function place()
	{
		const gap = 8;
		const box = link.getClientRects()[0]; // the link can wrap onto a second line
		const right = document.body.offsetWidth - card.offsetWidth - gap;
		const fits_below = box.bottom + gap + card.offsetHeight < window.innerHeight;
		card.style.left = Math.max(Math.min(box.left, right), gap) + 'px';
		card.style.top = (fits_below ? box.bottom + gap : Math.max(box.top - gap - card.offsetHeight, gap)) + 'px';
	}

	function show_after_delay(new_link)
	{
		if (new_link === link)
			return;
		hide();
		link = new_link;
		timer = setTimeout(function()
		{
			find_preview(new_link.getAttribute('href')).then(function(preview)
			{
				if (!preview || link !== new_link || !link.isConnected)
					return;
				fill_preview(card, preview);
				card.hidden = false;
				place();
				link.setAttribute('aria-describedby', card.id);
			});
		}, show_delay);
	}

	// the entries in a summary list already have the brief beside them
	const link_selector = 'a.m-doc:not(dl.m-doc dt a[href^="#"], ul.m-doc a)';
	function on_enter(e)
	{
		const target = e.target.closest(link_selector);
		if (target)
			show_after_delay(target);
		else if (link)
			hide();
	}

	article.addEventListener('pointerover', function(e)
	{
		if (e.pointerType === 'mouse')
			on_enter(e);
	});
	article.addEventListener('pointerleave', hide);
	article.addEventListener('focusin', function(e)
	{
		if (e.target.matches(':focus-visible'))
			on_enter(e);
	});
	article.addEventListener('focusout', hide);
	article.addEventListener('click', hide);
	window.addEventListener('scroll', function()
	{
		// the focus can scroll the page to a link before its card is visible
		if (!card.hidden)
			hide();
	}, {passive: true});
	document.addEventListener('keydown', function(e)
	{
		if (e.key === 'Escape')
			hide();
	});
	document.body.append(card);
}

/* ---- lightbox ---------------------------------------------------------------------------------------------------- */

function install_lightbox()
{
	const links = document.querySelectorAll('a.poxy-lightbox');
	if (!links.length)
		return;

	const image = make_element('img');
	const caption = make_element('p', {'class': 'poxy-lightbox-caption'});
	const dialog = make_element('dialog', {'class': 'poxy-lightbox-overlay', 'aria-label': 'Image'},
		make_element('button', {'class': 'poxy-lightbox-close', type: 'button', 'aria-label': 'Close'}, '\u00d7'),
		image,
		caption
	);
	dialog.addEventListener('click', function() { dialog.close(); });
	dialog.addEventListener('close', function() { image.removeAttribute('src'); });
	document.body.append(dialog);

	// doxygen gives a captioned image alt="Image" and puts the real text in the figcaption
	function caption_text(link, img)
	{
		const figure = link.closest('figure');
		const figcaption = figure ? figure.querySelector('figcaption') : null;
		if (figcaption && figcaption.textContent.trim())
			return figcaption.textContent.trim();
		return img ? img.alt : '';
	}

	links.forEach(function(link)
	{
		link.addEventListener('click', function(e)
		{
			// leave the modified clicks alone: they are how you open the original in a new tab
			if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0)
				return;
			const img = link.querySelector('img');
			e.preventDefault();
			image.src = link.href;
			image.alt = img ? img.alt : '';
			caption.textContent = caption_text(link, img);
			dialog.showModal();
		});
	});
}

/* ---- search ------------------------------------------------------------------------------------------------------ */

function is_text_input(element)
{
	return !!element && (element.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(element.tagName));
}

function install_mcss_search_shim()
{
	const input = document.getElementById('search-input');
	const is_open = function() { return window.location.hash === '#search'; };

	// the index can be bigger than the page, so only a reader who goes to the search loads it
	let is_loaded = false;
	const load_index = function()
	{
		if (!is_loaded)
			document.body.append(make_element('script', {src: 'searchdata-v2.js'}));
		is_loaded = true;
	};
	document.querySelectorAll('.m-doc-search-icon').forEach(function(button)
	{
		button.addEventListener('pointerenter', load_index);
		button.addEventListener('focus', load_index);
	});
	if (is_open())
		load_index();

	// when the index has loaded, m.css searches for the text that is in the input
	const oninput_impl = input.oninput;
	input.oninput = function(e)
	{
		if (Search.trie)
			oninput_impl.call(input, e);
	};
	input.disabled = false;

	const showSearch_impl = window.showSearch;
	window.showSearch = function()
	{
		load_index();
		if (is_open())
		{
			input.focus();
			return false;
		}
		showSearch_impl.apply(null);
		if (Search.trie)
			Search.searchAndRender(''); // removes the results of the last search
		return false;
	};

	// m.css does this only if a key or the button closes the search
	window.addEventListener('hashchange', function()
	{
		if (is_open())
			return;
		document.body.style.overflow = '';
		document.body.style.paddingRight = '';
	});

	const onkeydown_impl = document.onkeydown;
	document.onkeydown = function(e)
	{
		if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k')
		{
			is_open() ? hideSearch() : window.showSearch();
			return false;
		}
		if (is_open())
		{
			// m.css opens the selected result for every enter key, and focuses the input for every tab key
			if ((e.key === 'Enter' || e.key === 'Tab') && e.target instanceof HTMLButtonElement)
				return true;
			return onkeydown_impl.call(document, e);
		}
		// m.css also opens the search with the tab key, which the keyboard needs to move the focus
		if (e.key === 'Tab' || is_text_input(e.target))
			return true;
		if (e.key === '/' && !e.ctrlKey && !e.altKey && !e.metaKey)
		{
			window.showSearch();
			return false;
		}
		return onkeydown_impl.call(document, e);
	};
}

function install_search_results()
{
	const categories = [
		['All', null],
		['Types', ['class', 'struct', 'union', 'enum', 'typedef', 'concept']],
		['Functions', ['func', 'define']],
		['Values', ['var', 'enum val']],
		['Pages', ['page', 'group']],
		['Files', ['file', 'dir']],
		['Namespaces', ['namespace']]
	];
	const list = document.getElementById('search-results');
	const input = document.getElementById('search-input');
	const max_shown = 100;
	let category = 'All';

	const filters = make_element('div', {id: 'poxy-search-filters', role: 'group', 'aria-label': 'Filter', hidden: ''});
	const preview = make_element('div', {id: 'poxy-search-preview', hidden: ''});
	list.before(filters);
	list.after(preview);

	// m.css reads the limit for each search, and a filter can remove most of the results
	const search_impl = Search.search;
	Search.search = function(text)
	{
		this.maxResults = 1000;
		return search_impl.call(this, text);
	};

	// results are utf-8 bytes until fromUtf8()
	function make_result(result)
	{
		const typed_begin = result.name.length - Search.searchString.length - result.suffixLength;
		const typed_end = result.name.length - result.suffixLength;
		// the parameters of a function can have separators too
		const parameters = result.name.indexOf('(', typed_begin);
		const path = parameters < 0 ? result.name : result.name.slice(0, parameters);
		const separator = result.typeName === 'file' || result.typeName === 'dir' ? '/' : / \u00c2\u00bb |::/g;
		let leaf_begin = 0;
		if (separator === '/')
			leaf_begin = path.replace(/\/$/, '').lastIndexOf('/') + 1;
		else
			for (const match of path.matchAll(separator))
				leaf_begin = match.index + match[0].length;
		leaf_begin = Math.min(leaf_begin, typed_begin);

		const text = function(begin, end) { return Search.fromUtf8(result.name.slice(begin, end)); };
		const link = make_element('a', {href: result.url, 'data-md-link-title': text(typed_begin), 'data-kind': result.typeName});
		link.addEventListener('mouseover', selectResult);

		const name = make_element('span', {'class': 'poxy-result-name'},
			text(leaf_begin, typed_begin),
			make_element('mark', {}, text(typed_begin, typed_end)),
			text(typed_end)
		);
		const scope = result.alias ? Search.fromUtf8(result.alias) : text(0, leaf_begin).replace(/(::|\/| \u00bb )$/, '');
		link.append(
			make_element('span', {'class': 'm-label m-flat ' + result.cssClass}, result.typeName),
			name,
			make_element('span', {'class': 'poxy-result-scope'}, scope)
		);
		for (const [flag, label] of [[2, 'deprecated'], [4, 'deleted']])
		{
			if (result.flags & flag)
				name.after(make_element('span', {'class': 'm-label m-danger'}, label));
		}
		return make_element('li', {}, link);
	}

	function make_filters(results)
	{
		const suffix = results.length >= Search.maxResults ? '+' : '';
		const count = function(kinds)
		{
			return kinds ? results.filter(function(r) { return kinds.includes(r.typeName); }).length : results.length;
		};
		const available = categories.filter(function([name, kinds]) { return name === category || count(kinds); });
		filters.hidden = available.length <= 2 && category === 'All';
		filters.replaceChildren(...available.map(function([name, kinds])
		{
			const button = make_element('button', {type: 'button', 'aria-pressed': name === category},
				name, make_element('span', {}, count(kinds) + suffix));
			button.addEventListener('click', function()
			{
				category = name;
				Search.searchAndRender(input.value);
				input.focus();
			});
			return button;
		}));
	}

	Search.renderResults = function([results, completion])
	{
		const set_visible = function(id, visible)
		{
			document.getElementById(id).style.display = visible ? 'block' : 'none';
		};
		const has_text = input.value.trim().length > 0; // m.css drops the characters that it does not find
		const kinds = categories.find(function([name]) { return name === category; })[1];
		const matching = results.filter(function(r) { return has_text && (!kinds || kinds.includes(r.typeName)); });

		set_visible('search-help', !has_text);
		set_visible('search-notfound', has_text && !matching.length);
		set_visible('search-results', matching.length > 0);
		list.replaceChildren(...matching.slice(0, max_shown).map(make_result));
		if (has_text)
			make_filters(results);
		else
		{
			category = 'All';
			filters.hidden = true;
		}

		if (list.firstChild)
		{
			list.firstChild.id = 'search-current';
			list.scrollTop = 0;
			if (this.autocompleteNextInputEvent && completion.length && input.selectionEnd === input.value.length)
			{
				const length = input.value.length;
				input.value += this.fromUtf8(completion);
				input.setSelectionRange(length, input.value.length);
			}
		}

		// a pointer that has not moved must not select the result that appears under it
		this.mouseMovedSinceLastRender = false;
		this.autocompleteNextInputEvent = false;
	};

	// m.css moves the 'search-current' id when the selection changes
	const show_delay = 80; // in milliseconds
	let shown = null;
	let timer = null;
	new MutationObserver(function()
	{
		const current = document.getElementById('search-current');
		const link = current ? current.firstElementChild : null;
		if (link === shown)
			return;
		shown = link;
		clearTimeout(timer);
		if (!link)
		{
			preview.hidden = true;
			return;
		}
		// an arrow key that is held down selects many results
		timer = setTimeout(function()
		{
			find_preview(link.getAttribute('href')).then(function(data)
			{
				if (shown !== link)
					return;
				preview.hidden = !data;
				if (data)
					fill_preview(preview, data);
			});
		}, show_delay);
	}).observe(list, {childList: true, subtree: true, attributes: true, attributeFilter: ['id']});
}

function show_mac_shortcuts()
{
	if (!/Mac|iPhone|iPad/.test(navigator.platform))
		return;
	document.querySelectorAll('#navigation kbd, .m-doc-search-header kbd').forEach(function(kbd)
	{
		kbd.textContent = kbd.textContent.replace('Ctrl ', '\u2318');
	});
}

/* ---- start ------------------------------------------------------------------------------------------------------- */

install_mcss_search_shim();

// false if the theme is 'custom': the page does not have poxy.css
if (document.documentElement.classList.contains('poxy-js'))
{
	install_header_title();
	install_search_results();
	install_collapsible_toc();
	install_copy_buttons();
	install_previews();
	show_mac_shortcuts();
}

install_lightbox();
window.addEventListener('hashchange', replace_old_anchor);
replace_old_anchor();
install_toc_scrollspy(); // last, because it measures the page
