use vstd::prelude::*;

use vstd_extra::prelude::{TreePath};
use aster_common::prelude::*;

verus! {

pub tracked struct ConcreteCursor {
    pub tracked tree: PageTableTreeModel,
    pub tracked locked_subtree: PageTableNodeModel,
    pub tracked path: PageTableTreePathModel,
    // Ghost fields to capture key properties for verification
    pub ghost level: PagingLevel,                 // Current level of the cursor
    pub ghost va: Vaddr,                          // Virtual address the cursor points to
    pub ghost guard_level: PagingLevel,           // Level up to which locks are held
    pub ghost barrier_va_start: Vaddr,            // Start of locked virtual address range
    pub ghost barrier_va_end: Vaddr,              // End of locked virtual address range
}

impl ConcreteCursor {
    // A type invariant is a rule that must always be true for a type’s valid objects.
    pub open spec fn inv(self) -> bool {
        &&& self.tree.inv()
        &&& self.path.inv()
        &&& self.tree@.on_tree(self.locked_subtree@)
        // Specifications for the ghost fields based on relationships and constraints
        &&& self.level == NR_LEVELS() - self.path@.len()
        &&& self.va == self.path.vaddr()
        &&& 0 < self.level <= self.guard_level
        &&& 0 < self.guard_level <= NR_LEVELS()
        &&& self.barrier_va_start <= self.va < self.barrier_va_end
        &&& self.va % PAGE_SIZE() == 0
        &&& self.va % page_size_at_level::<CONST_NR_LEVELS>(self.level as int) == 0
        &&& self.barrier_va_start < self.barrier_va_end
        &&& self.barrier_va_start % PAGE_SIZE() == 0
        &&& self.barrier_va_end % PAGE_SIZE() == 0
        // Locked region relation
        &&& {
            let barrier_lv = NR_LEVELS() - self.guard_level;
            let locked_path = self.tree@.get_path(self.locked_subtree@);
            let barrier_start_path = PageTableTreePathModel::from_va(self.barrier_va_start);
            let barrier_end_path = PageTableTreePathModel::from_va((self.barrier_va_end - 1) as usize);
            barrier_lv == self.locked_subtree@.level &&
            (forall|i: int|
                0 <= i < barrier_lv ==> locked_path.index(i) == barrier_start_path@.index(i)
                    && locked_path.index(i) == barrier_end_path@.index(i)) &&
            (self.locked_subtree@.is_leaf() || barrier_start_path@.index(barrier_lv)
                != barrier_end_path@.index(barrier_lv))
        }
    }

    // Helper function to check if the cursor is at a valid position within its locked region
    pub open spec fn is_valid_position(&self) -> bool {
        &&& self.barrier_va_start <= self.va < self.barrier_va_end
        &&& self.va % PAGE_SIZE() == 0
        &&& self.va % page_size_at_level::<CONST_NR_LEVELS>(self.level as int) == 0
    }

    // Helper function to compute the page size at the current level
    pub open spec fn current_page_size(&self) -> nat {
        page_size_at_level::<CONST_NR_LEVELS>(self.level as int) as nat
    }

    // Helper function to determine if moving forward would stay within the locked region
    pub open spec fn can_move_forward_within_barrier(&self) -> bool {
        let next_va = self.va + self.current_page_size();
        next_va <= self.barrier_va_end
    }
}

} // verus!