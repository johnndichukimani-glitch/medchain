
    document.addEventListener('DOMContentLoaded', function() {
        // Desktop dropdown functionality
        const userProfile = document.getElementById('user-profile');
        const dropdownMenu = document.getElementById('dropdown-menu');
        
        if (userProfile && dropdownMenu) {
            userProfile.addEventListener('click', function() {
                const expanded = this.getAttribute('aria-expanded') === 'true';
                this.setAttribute('aria-expanded', !expanded);
                
                if (!expanded) {
                    dropdownMenu.classList.remove('hidden', 'opacity-0', 'scale-95');
                    dropdownMenu.classList.add('opacity-100', 'scale-100');
                } else {
                    setTimeout(() => {
                        dropdownMenu.classList.add('hidden');
                    }, 300);
                    dropdownMenu.classList.remove('opacity-100', 'scale-100');
                    dropdownMenu.classList.add('opacity-0', 'scale-95');
                }
            });
            
            // Close dropdown when clicking outside
            document.addEventListener('click', function(event) {
                if (!userProfile.contains(event.target) && !dropdownMenu.contains(event.target)) {
                    userProfile.setAttribute('aria-expanded', 'false');
                    setTimeout(() => {
                        dropdownMenu.classList.add('hidden');
                    }, 300);
                    dropdownMenu.classList.remove('opacity-100', 'scale-100');
                    dropdownMenu.classList.add('opacity-0', 'scale-95');
                }
            });
        }
        
        // Mobile menu functionality
        const mobileMenuButton = document.getElementById('mobile-menu-button');
        const mobileMenu = document.getElementById('mobile-menu');
        
        if (mobileMenuButton && mobileMenu) {
            mobileMenuButton.addEventListener('click', function() {
                const isOpen = mobileMenu.classList.contains('opacity-100');
                
                if (!isOpen) {
                    mobileMenu.classList.remove('hidden');
                    setTimeout(() => {
                        mobileMenu.classList.remove('opacity-0', 'scale-95');
                        mobileMenu.classList.add('opacity-100', 'scale-100');
                    }, 10);
                    // Rotate the hamburger icon to X
                    this.querySelector('i').classList.add('rotate-90');
                } else {
                    mobileMenu.classList.remove('opacity-100', 'scale-100');
                    mobileMenu.classList.add('opacity-0', 'scale-95');
                    setTimeout(() => {
                        mobileMenu.classList.add('hidden');
                    }, 300);
                    // Return hamburger icon to normal
                    this.querySelector('i').classList.remove('rotate-90');
                }
            });
        }
        
        // Header scroll behavior
        const header = document.querySelector('header');
        let lastScrollTop = 0;
        
        window.addEventListener('scroll', function() {
            const scrollTop = window.pageYOffset || document.documentElement.scrollTop;
            
            if (scrollTop > lastScrollTop && scrollTop > 100) {
                // Scrolling down - hide header with slight opacity
                header.style.transform = 'translateY(-100%)';
                header.style.opacity = '0.8';
            } else {
                // Scrolling up - show header
                header.style.transform = 'translateY(0)';
                header.style.opacity = '1';
            }
            
            if (scrollTop > 50) {
                // Add shadow when scrolled
                header.classList.add('shadow-lg', 'shadow-black/20', 'bg-black/50');
                header.classList.remove('bg-black/30');
            } else {
                // Remove shadow at top
                header.classList.remove('shadow-lg', 'shadow-black/20', 'bg-black/50');
                header.classList.add('bg-black/30');
            }
            
            lastScrollTop = scrollTop;
        });
        
        // Add visual feedback on link hover for accessibility
        const navLinks = document.querySelectorAll('nav a');
        navLinks.forEach(link => {
            link.addEventListener('focus', () => {
                link.classList.add('ring-2', 'ring-indigo-500', 'ring-opacity-50');
            });
            link.addEventListener('blur', () => {
                link.classList.remove('ring-2', 'ring-indigo-500', 'ring-opacity-50');
            });
        });
    });

