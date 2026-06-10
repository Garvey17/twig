import logging
from typing import Dict, Optional
from anthropic import AsyncAnthropic
from app.config import settings

logger = logging.getLogger(__name__)

class ContentGenerator:
    TONE_INSTRUCTIONS = {
        "developer": (
            "Write like a passionate, opinionated backend/systems engineer. "
            "Focus on technical details, architecture decisions, performance, code cleanliness, or lessons learned. "
            "Use standard developer lingo. Keep it authentic, raw, and direct. Avoid corporate jargon."
        ),
        "hype": (
            "Write with immense energy and enthusiasm! Use emojis (🚀, 🔥, ⚡), exclamation points, and highly engaging words. "
            "Frame this commit as a massive breakthrough, a game-changing feature, or a monumental step forward. "
            "Make the community excited to try it out!"
        ),
        "professional": (
            "Write in a polished, professional, and clear product marketing voice. "
            "Focus on business value, user experience, reliability, security, and feature benefits. "
            "Perfect for official product announcements or changelogs. Keep it elegant, structured, and informative."
        ),
        "educational": (
            "Write in a supportive, informative, and pedagogical tone. "
            "Explain *why* this change was made, *how* it works under the hood, and what concepts are involved. "
            "Help the reader learn something new from this commit. Great for tutorials or detailed explainers."
        )
    }

    @classmethod
    def _generate_fallback(cls, message: str, change_type: str, tone_preset: str, platform: str) -> str:
        """Generates a high-quality fallback post locally when Anthropic API is unavailable."""
        msg_clean = message.split("\n")[0].strip()
        
        if platform == "twitter":
            if tone_preset == "hype":
                return f"🔥 JUST DEPLOYED: {msg_clean}! 🚀 This change is going to make everything 10x faster and more reliable. Check it out now! ⚡ #buildinpublic"
            elif tone_preset == "professional":
                return f"We have successfully released a new update: {msg_clean}. This enhancement improves system capabilities and developer experience. Learn more in our changelog."
            elif tone_preset == "educational":
                return f"Ever wondered how to handle a {change_type}? In our latest update, we resolved '{msg_clean}' by refactoring our pipeline. Here is why it matters: security & performance!"
            else:  # developer
                return f"Shipped: {msg_clean}. Ported to FastAPI, direct DB session injection, and pure pydantic configuration. Runs like a dream. 💻 #developer #coding"
        else:  # discord
            prefix = "📢 **Twig Autonomous Release Notification** 📢\n\n"
            if tone_preset == "hype":
                return (
                    f"{prefix}⚡ **NEW UPDATE IS LIVE!** ⚡\n"
                    f"We just pushed: `{msg_clean}`\n\n"
                    f"🔥 *What a game-changer!* The pipeline is fully automated and running faster than ever. Get in there and check it out! 🚀🔥"
                )
            elif tone_preset == "professional":
                return (
                    f"{prefix}💼 **Official Release Notice**\n"
                    f"**Commit:** `{msg_clean}`\n"
                    f"**Classification:** `{change_type.capitalize()}`\n\n"
                    f"This update addresses key workflow efficiencies. Please report any issues directly in the repository."
                )
            elif tone_preset == "educational":
                return (
                    f"{prefix}🧠 **Under the Hood: Deep Dive**\n"
                    f"We recently deployed: `{msg_clean}`\n\n"
                    f"**Why this change?** As part of our transition to FastAPI, we needed a robust, async mechanism for processing changes. "
                    f"By leveraging SQLAlchemy's `async_session` and Arq workers, we eliminated blocking calls and increased queue throughput."
                )
            else:  # developer
                return (
                    f"{prefix}🛠️ **git commit -m \"{msg_clean}\"**\n"
                    f"**Type:** `{change_type}`\n\n"
                    f"**Changes summary:** Ported pipeline to pure async Python. Wrote custom `DiffParser` and `CommitAnalyzer` to parse unified diffs on-the-fly and classify chunks. Fully decoupled from old front-end NextAuth baggage."
                )

    @classmethod
    async def generate_post(
        cls,
        message: str,
        diff_text: str,
        change_type: str,
        keywords: list,
        tone_preset: str,
        platform: str
    ) -> str:
        """
        Generates a social media post (draft) for Twitter or Discord using Claude.
        If DRY_RUN is enabled or no API key is found, falls back to local generation.
        """
        tone_preset = tone_preset.lower()
        if tone_preset not in cls.TONE_INSTRUCTIONS:
            tone_preset = "developer"
            
        if not settings.ANTHROPIC_API_KEY or settings.DRY_RUN:
            logger.info("Using local fallback for generated post (dry run or missing Anthropic API key)")
            return cls._generate_fallback(message, change_type, tone_preset, platform)
            
        # Truncate diff text if too long to prevent context overflow (max 8000 chars)
        truncated_diff = diff_text[:8000]
        if len(diff_text) > 8000:
            truncated_diff += "\n\n[... diff truncated for brevity ...]"
            
        system_prompt = (
            "You are an expert developer advocate, technical copywriter, and developer marketing agent.\n"
            "Your task is to write a highly compelling, authentic social media post summarizing a git commit.\n\n"
            f"PLATFORM: Generate content specifically optimized for: {platform.upper()}.\n"
            f"TONE STYLE: {cls.TONE_INSTRUCTIONS[tone_preset]}\n\n"
            "RULES:\n"
        )
        
        if platform == "twitter":
            system_prompt += (
                "1. STRICTLY keep the post under 270 characters (Twitter limit is 280, leave a small margin).\n"
                "2. Do NOT use bulleted lists. Keep it as one short paragraph, or 2 very short lines.\n"
                "3. Use 1 or 2 relevant hashtags, but no more.\n"
                "4. Make it punchy, attention-grabbing, and professional. Avoid standard boring templates.\n"
                "5. Return ONLY the final post text. No explanations, no wrapper quotes, no metadata.\n"
            )
        else:  # discord
            system_prompt += (
                "1. You have a much larger character limit. Write a structured, highly formatted markdown announcement.\n"
                "2. Use markdown formatting like bold text, inline code headers, lists, or blockquotes to make it highly readable and visually engaging.\n"
                "3. Keep it to a few paragraphs/sections maximum. Don't write a novel.\n"
                "4. Return ONLY the final markdown post text. No introduction, no metadata, no wrapper quotes.\n"
            )
            
        user_content = (
            f"COMMIT MESSAGE:\n{message}\n\n"
            f"CHANGE TYPE: {change_type}\n"
            f"KEYWORDS/TECH INVOLVED: {', '.join(keywords)}\n\n"
            f"GIT UNIFIED DIFF:\n{truncated_diff}\n"
        )
        
        try:
            logger.info(f"Invoking Anthropic API to generate post for {platform} with tone: {tone_preset}")
            client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
            
            response = await client.messages.create(
                model="claude-3-5-sonnet-20241022",
                max_tokens=400 if platform == "twitter" else 1500,
                temperature=0.75,
                system=system_prompt,
                messages=[
                    {"role": "user", "content": user_content}
                ]
            )
            
            result = response.content[0].text.strip()
            
            # Clean up potential leading/trailing quotes Claude might generate
            if result.startswith('"') and result.endswith('"'):
                result = result[1:-1].strip()
            if result.startswith("'") and result.endswith("'"):
                result = result[1:-1].strip()
                
            return result
            
        except Exception as e:
            logger.error(f"Failed to generate post via Anthropic API: {e}. Falling back to template.")
            return cls._generate_fallback(message, change_type, tone_preset, platform)
