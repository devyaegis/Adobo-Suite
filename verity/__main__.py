import sys

if "--web" in sys.argv:
    from .app import main
    main()
else:
    from .desktop.app import main
    sys.exit(main([a for a in sys.argv[1:] if not a.startswith("--")]))
