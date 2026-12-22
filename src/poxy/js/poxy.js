function do_with_debounce(fn)
{
	fn();
	setTimeout(function() { fn(); }, 200);
}

function set_theme(theme)
{
	localStorage.setItem('poxy-theme', theme);
	document.documentElement.className = 'poxy-theme-' + theme;
	console.log("poxy theme set to '" + theme + "'");
}

function initialize_theme(default_theme)
{
	current = localStorage.getItem('poxy-theme');
	if (!current)
		current = default_theme
	set_theme(current);
}

function toggle_theme()
{
	current = localStorage.getItem('poxy-theme');
	if (!current || current === 'light')
		set_theme('dark');
	else
		set_theme('light');
}

function install_lightbox()
{
	const links = document.querySelectorAll('a.poxy-lightbox');
	if (!links.length)
		return;

	let overlay = null;
	let image = null;
	let caption = null;
	let opener = null;

	function hide()
	{
		if (!overlay || overlay.hidden)
			return;
		overlay.classList.remove('poxy-lightbox-visible');
		overlay.hidden = true;
		image.removeAttribute('src');
		document.body.classList.remove('poxy-lightbox-open');
		if (opener)
			opener.focus();
		opener = null;
	}

	function build()
	{
		overlay = document.createElement('div');
		overlay.className = 'poxy-lightbox-overlay';
		overlay.hidden = true;
		overlay.setAttribute('role', 'dialog');
		overlay.setAttribute('aria-modal', 'true');

		const close_button = document.createElement('button');
		close_button.className = 'poxy-lightbox-close';
		close_button.setAttribute('type', 'button');
		close_button.setAttribute('aria-label', 'Close');
		close_button.innerHTML = '&times;';
		overlay.appendChild(close_button);

		image = document.createElement('img');
		overlay.appendChild(image);

		caption = document.createElement('p');
		caption.className = 'poxy-lightbox-caption';
		overlay.appendChild(caption);

		overlay.addEventListener('click', hide);
		document.body.appendChild(overlay);
	}

	// doxygen gives a captioned image alt="Image" and puts the real text in the figcaption
	function caption_text(link, img)
	{
		const figure = link.closest('figure');
		const figcaption = figure ? figure.querySelector('figcaption') : null;
		if (figcaption && figcaption.textContent.trim())
			return figcaption.textContent.trim();
		return img ? img.alt : '';
	}

	function show(href, alt, text)
	{
		if (!overlay)
			build();
		image.src = href;
		image.alt = alt || '';
		caption.textContent = text || '';
		overlay.hidden = false;
		document.body.classList.add('poxy-lightbox-open');
		// a frame between display and opacity, or the transition never runs
		requestAnimationFrame(function() { overlay.classList.add('poxy-lightbox-visible'); });
		overlay.querySelector('.poxy-lightbox-close').focus();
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
			opener = link;
			show(link.href, img ? img.alt : '', caption_text(link, img));
		});
	});

	document.addEventListener('keydown', function(e)
	{
		if (e.key === 'Escape')
			hide();
	});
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

function install_mcss_search_shim()
{
	let showSearch_impl = window.showSearch;
	window.showSearch = function()
	{
		if (window.location.hash == '#search')
		{
			document.getElementById('search-input').focus();
			return false;
		}
		return showSearch_impl.apply(null);
	};
}

document.addEventListener('DOMContentLoaded', install_lightbox);
document.addEventListener('DOMContentLoaded', install_toc_scrollspy);

/*
$(function()
{
	page_header = $('body > header')[0]

	fix_body_header_padding = function()
	{
		document.body.style.paddingTop = page_header.offsetHeight + 'px';
	};

	$(page_header).resize(function()
	{
		do_with_debounce(fix_body_header_padding);
	});

	do_with_debounce(fix_body_header_padding);
});
*/
