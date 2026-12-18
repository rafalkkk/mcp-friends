import random

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

from permissions import requires
from random_quotes.resources import QUOTES

mcp = FastMCP("Random Quotes")


def _sentences_for_category(category: str) -> list[str]:
    try:
        return QUOTES[category]
    except KeyError:
        raise ToolError(
            f"Unknown category {category!r}. Available categories: {', '.join(QUOTES)}"
        ) from None


@mcp.tool(auth=requires("RANDOM_QUOTES_PERM"))
def list_categories() -> list[str]:
    """List the available quote categories."""
    return list(QUOTES)


@mcp.tool(auth=requires("RANDOM_QUOTES_PERM"))
def list_sentences(category: str) -> list[str]:
    """List all sentences in a category."""
    return _sentences_for_category(category)


@mcp.tool(auth=requires("RANDOM_QUOTES_PERM"))
def random_sentence_from_category(category: str) -> str:
    """Select a random sentence from a category."""
    return random.choice(_sentences_for_category(category))


@mcp.tool(auth=requires("RANDOM_QUOTES_PERM"))
def random_sentence() -> str:
    """Select a random sentence from any category."""
    sentences = [sentence for category in QUOTES.values() for sentence in category]
    return random.choice(sentences)
