"""H-Line Station – all-in-one hydrogen line display for the Discovery Dish."""
import sys

if __name__ == "__main__":
    if "--receiver-child" in sys.argv:
        import os
        from hline.receiver_child import main
        os._exit(main())
    else:
        from hline.app import main
        main()
