import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

class CommitAnalyzer:
    @staticmethod
    def detect_change_type(message: str, files: List[str]) -> str:
        """
        Detects the change type of a commit using Conventional Commits patterns
        and file-extension fallbacks.
        """
        msg_lower = message.lower().strip()
        
        # 1. Check Conventional Commits prefix patterns
        # e.g., "feat: add oauth", "fix(auth): correct token refresh"
        patterns = {
            "feature": r"^(feat|feature|add|new)(\(.+?\))?\s*:",
            "fix": r"^(fix|bugfix|correct|resolve)(\(.+?\))?\s*:",
            "refactor": r"^(refactor|cleanup|simplify)(\(.+?\))?\s*:",
            "perf": r"^(perf|performance|optimize)(\(.+?\))?\s*:",
            "docs": r"^(docs|doc|documentation|readme)(\(.+?\))?\s*:",
            "test": r"^(test|tests|spec|specs)(\(.+?\))?\s*:",
            "chore": r"^(chore|build|ci|deps|release)(\(.+?\))?\s*:"
        }
        
        for change_type, pattern in patterns.items():
            if re.match(pattern, msg_lower):
                return change_type
                
        # 2. Check keyword matching inside the message if no formal prefix is found
        if any(w in msg_lower for w in ["fix", "bug", "crash", "issue", "error", "correct"]):
            return "fix"
        if any(w in msg_lower for w in ["feature", "add", "implement", "create", "support"]):
            return "feature"
        if any(w in msg_lower for w in ["refactor", "clean", "rewrite", "simplify"]):
            return "refactor"
        if any(w in msg_lower for w in ["perf", "speed", "fast", "optimize", "cache"]):
            return "perf"
        if any(w in msg_lower for w in ["doc", "readme", "markdown", "changelog"]):
            return "docs"
        if any(w in msg_lower for w in ["test", "spec", "jest", "pytest"]):
            return "test"
            
        # 3. Fallback based on file extensions changed
        if files:
            extensions = [f.split(".")[-1].lower() for f in files if "." in f]
            if all(ext in ["md", "txt", "rst"] for ext in extensions):
                return "docs"
            if all(any(x in f.lower() for x in ["test", "spec"]) for f in files):
                return "test"
            if all(ext in ["json", "yaml", "yml", "toml", "lock"] for ext in extensions):
                return "chore"
                
        return "feature"  # Default fallback change type

    @staticmethod
    def extract_keywords(message: str, files: List[str]) -> List[str]:
        """Extracts descriptive keywords and technologies from the commit message and files changed."""
        keywords = set()
        
        # Technology keywords based on file extension
        tech_map = {
            "py": "Python",
            "js": "JavaScript",
            "ts": "TypeScript",
            "tsx": "React",
            "jsx": "React",
            "rs": "Rust",
            "go": "Go",
            "java": "Java",
            "cpp": "C++",
            "cs": "C#",
            "rb": "Ruby",
            "sh": "Shell",
            "sql": "SQL",
            "tf": "Terraform",
            "kt": "Kotlin",
            "swift": "Swift",
            "yaml": "YAML",
            "yml": "YAML",
            "dockerfile": "Docker",
            "docker-compose.yml": "Docker"
        }
        
        for file in files:
            parts = file.lower().split("/")
            # Add directory names as keywords for context
            if len(parts) > 1:
                for part in parts[:-1]:
                    if part in ["auth", "database", "db", "api", "ui", "components", "pages", "routes", "models", "services", "pipeline", "worker", "utils", "lib"]:
                        keywords.add(part.capitalize())
                        
            # File name tech map
            basename = parts[-1]
            if "." in basename:
                ext = basename.split(".")[-1]
                if ext in tech_map:
                    keywords.add(tech_map[ext])
            elif "dockerfile" in basename:
                keywords.add("Docker")
                
        # Word extraction from commit message
        # Exclude common stop words
        stop_words = {
            "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "with", "by", 
            "about", "against", "between", "into", "through", "during", "before", "after", 
            "above", "below", "of", "up", "down", "off", "over", "under", "again", "further", 
            "then", "once", "here", "there", "when", "where", "why", "how", "all", "any", 
            "both", "each", "few", "more", "most", "other", "some", "such", "no", "nor", 
            "not", "only", "own", "same", "so", "than", "too", "very", "s", "t", "can", "will", 
            "just", "should", "now", "add", "added", "adding", "fix", "fixed", "fixing", "update", "updated"
        }
        
        words = re.findall(r"\b[a-zA-Z]{3,15}\b", message.lower())
        for word in words:
            if word not in stop_words:
                # Add word capitalized
                keywords.add(word.capitalize())
                
        # Limit to top 8 keywords to avoid overloading
        return list(keywords)[:8]

    @classmethod
    def analyze_commit(cls, message: str, parsed_diff: Dict[str, Any]) -> Dict[str, Any]:
        """Performs structural commit analysis."""
        files = parsed_diff.get("files_changed", [])
        change_type = cls.detect_change_type(message, files)
        keywords = cls.extract_keywords(message, files)
        
        # Build 1-line clean summary of the message
        # Strip conventional commits prefix and issues tags like (#123)
        summary = message.split("\n")[0].strip()
        summary = re.sub(r"^(feat|feature|fix|bugfix|refactor|perf|docs|test|chore|build|ci|deps|release)(\(.+?\))?\s*:\s*", "", summary, flags=re.IGNORECASE)
        summary = re.sub(r"\s*\(#\d+\)\s*$", "", summary)
        
        return {
            "changeType": change_type,
            "summary": summary,
            "keywords": keywords,
            "filesChanged": files
        }
