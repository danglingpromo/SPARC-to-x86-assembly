"""f77port - offline helper toolchain for porting Sun f77 / SPARC assembly to x86-64 gfortran.

Modules:
    flags     : translate Sun WorkShop f77 flags to the closest gfortran flag set
    asmparse  : dialect-tolerant assembly text parser (SPARC and x86-64 AT&T)
    opclass   : map mnemonics to semantic operation classes
    compare   : op-class histograms, leak detection, loop bodies, ratio comparison
    normalize : rewrite x86-64 assembly to reproduce SPARC rounding behaviour
    cli       : command line interface
"""

__version__ = "0.1.0"