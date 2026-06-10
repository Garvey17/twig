import re
import logging
from typing import Dict, List, Any

logger = logging.getLogger(__name__)

class DiffParser:
    @staticmethod
    def classify_file(filename: str) -> str:
        """Classifies a file based on its extension and directory structure."""
        filename_lower = filename.lower()
        
        # Test files
        if any(x in filename_lower for x in ["/test/", "/tests/", "test_", "_test", ".test.", ".spec."]):
            return "test"
            
        # Documentation
        if any(filename_lower.endswith(ext) for ext in [".md", ".txt", ".rst", ".adoc", "license", "contributing"]):
            return "doc"
            
        # Configuration & Infrastructure
        if any(filename_lower.endswith(ext) for ext in [".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".cfg", ".xml"]) or \
           any(x in filename_lower for x in ["dockerfile", "docker-compose", "jenkinsfile", "makefile", "package.json", "requirements.txt", "setup.py", "gemfile"]):
            return "config"
            
        # Code files
        code_extensions = [
            ".py", ".js", ".ts", ".jsx", ".tsx", ".rs", ".go", ".c", ".cpp", ".h", 
            ".hpp", ".cs", ".java", ".rb", ".php", ".sh", ".scala", ".kt", ".swift", ".m"
        ]
        if any(filename_lower.endswith(ext) for ext in code_extensions):
            return "code"
            
        return "other"

    @staticmethod
    def parse_diff(diff_text: str) -> Dict[str, Any]:
        """
        Parses a unified diff string and returns structured analysis:
        - files_changed: list of files modified/added/deleted
        - additions: total lines added
        - deletions: total lines deleted
        - file_details: detailed breakdown of changes per file
        """
        if not diff_text:
            return {
                "files_changed": [],
                "additions": 0,
                "deletions": 0,
                "file_details": []
            }

        files_changed = []
        file_details = []
        total_additions = 0
        total_deletions = 0
        
        # Split diff into file chunks using "diff --git" as boundary
        chunks = re.split(r'^diff --git ', diff_text, flags=re.MULTILINE)
        
        for chunk in chunks:
            if not chunk.strip():
                continue
                
            lines = chunk.splitlines()
            if not lines:
                continue
                
            # Parse file paths
            # Usually: a/path/to/file b/path/to/file
            header_line = lines[0]
            match = re.search(r'a/(.*?)\s+b/(.*)$', header_line)
            
            if match:
                file_path = match.group(2)
            else:
                # Fallback path extraction if header is in different format
                path_match = re.search(r'--- (?:a/)?(.*)\n\+\+\+ (?:b/)?(.*)', chunk)
                if path_match:
                    file_path = path_match.group(2)
                else:
                    # Generic header parsing
                    file_path = header_line.split(" ")[-1].replace("b/", "").strip()
            
            # Clean up potential dev/null paths for deleted files
            if file_path == "/dev/null":
                match_a = re.search(r'a/(.*?)\s+', header_line)
                if match_a:
                    file_path = match_a.group(1)
                else:
                    file_path = "deleted_file"
            
            file_additions = 0
            file_deletions = 0
            
            for line in lines[1:]:
                # Only count lines starting with + or - in hunk body (ignore header lines like +++ or ---)
                if line.startswith("+++") or line.startswith("---") or line.startswith("@@"):
                    continue
                if line.startswith("+"):
                    file_additions += 1
                elif line.startswith("-"):
                    file_deletions += 1
            
            classification = DiffParser.classify_file(file_path)
            
            files_changed.append(file_path)
            file_details.append({
                "path": file_path,
                "type": classification,
                "additions": file_additions,
                "deletions": file_deletions
            })
            
            total_additions += file_additions
            total_deletions += file_deletions
            
        return {
            "files_changed": files_changed,
            "additions": total_additions,
            "deletions": total_deletions,
            "file_details": file_details
        }
